#!/usr/bin/python

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import collections
import glob
import os
import re

DOCUMENTATION = '''
---
module: kolla_package_report
short_description: Report packages installed separately in many kolla images
description:
  - Compares the packages installed in each kolla image with its parent
    image, using one file per image listing installed package names.
  - Reports packages installed separately in more than I(threshold) images,
    with the closest common parent image they could be moved to, and
    packages an image removes compared with its parent.
options:
  dockerfile_dir:
    description: Path to the Dockerfiles rendered by kolla-build, used to
      find each image's parent.
    required: true
    type: path
  pkgdir:
    description: Path to the package lists, one C(<image>.txt) per image
      with one package name per line.
    required: true
    type: path
  threshold:
    description: Report packages installed separately in more than this many
      images.
    type: int
    default: 10
'''

EXAMPLES = '''
- name: Report packages installed in kolla images
  kolla_package_report:
    dockerfile_dir: /home/zuul/zuul-output/logs/kolla/build/work_dir/docker
    pkgdir: /home/zuul/zuul-output/logs/kolla/packages
  register: result
'''

RETURN = '''
candidates:
  description: Packages to consider moving to a parent image.
  returned: always
  type: list
removals:
  description: Packages each image removes compared with its parent.
  returned: always
  type: list
skipped:
  description: Images skipped because their parent has no package list.
  returned: always
  type: list
package_warnings:
  description: One line per candidate and per image removing packages.
  returned: always
  type: list
report:
  description: Human readable report.
  returned: always
  type: str
'''

# rpm's pseudo-package for imported GPG keys, not an installed package.
IGNORED_PACKAGES = {'gpg-pubkey'}

HEREDOC = re.compile(r'<<(-?)(["\']?)([A-Za-z_][A-Za-z0-9_]*)\2')


def instructions(content):
    """Yield (INSTRUCTION, arguments) for each instruction of a Dockerfile.

    Continuation lines are joined, and empty lines, comments (also inside a
    continued instruction) and heredoc bodies are skipped. The escape parser
    directive is not supported.
    """
    lines = content.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        i += 1
        if not line or line.startswith('#'):
            continue
        parts = [line]
        while parts[-1].endswith('\\') and i < len(lines):
            parts[-1] = parts[-1][:-1]
            line = lines[i].strip()
            i += 1
            # Empty and comment lines don't end a continued instruction.
            parts.append('\\' if not line or line.startswith('#') else line)
        if parts[-1].endswith('\\'):
            parts[-1] = parts[-1][:-1]
        words = ' '.join(p.strip() for p in parts if p.strip()).split(None, 1)
        keyword, arguments = words[0].upper(), ''.join(words[1:])
        if keyword in ('RUN', 'COPY', 'ADD'):
            for heredoc in HEREDOC.finditer(arguments):
                while i < len(lines):
                    body = lines[i].rstrip()
                    i += 1
                    if heredoc.group(1):
                        body = body.lstrip('\t')
                    if body == heredoc.group(3):
                        break
        yield keyword, arguments.strip()


def parse_parent(content):
    """Return the image the final stage of a Dockerfile is built from."""
    parent = None
    for instruction, arguments in instructions(content):
        if instruction == 'FROM':
            # Skip flags such as --platform=...
            parent = next((arg for arg in arguments.split()
                           if not arg.startswith('--')), parent)
    if parent is None:
        return None
    return parent.split('@')[0].rsplit('/', 1)[-1].split(':')[0]


def read_packages(path):
    with open(path) as f:
        return {line.strip() for line in f
                if line.strip() and line.strip() not in IGNORED_PACKAGES}


def ancestors(image, parents):
    """Return the parent chain of an image, root first."""
    chain, seen = [], {image}
    cur = parents.get(image)
    while cur and cur not in seen:
        chain.append(cur)
        seen.add(cur)
        cur = parents.get(cur)
    return chain[::-1]


def common_parent(images, parents):
    common = None
    for level in zip(*[ancestors(i, parents) for i in images]):
        if len(set(level)) != 1:
            break
        common = level[0]
    return common


def analyse(dockerfile_dir, pkgdir, threshold):
    parents = {}
    for dirpath, _, filenames in os.walk(dockerfile_dir):
        if 'Dockerfile' in filenames:
            with open(os.path.join(dirpath, 'Dockerfile')) as f:
                parents[os.path.basename(dirpath)] = parse_parent(f.read())
    # Only images built in this run count as parents.
    parents = {i: p if p in parents else None for i, p in parents.items()}

    pkgs = {}
    for filename in sorted(glob.glob(os.path.join(pkgdir, '*.txt'))):
        image = os.path.splitext(os.path.basename(filename))[0]
        pkgs[image] = read_packages(filename)

    added, removals, skipped = {}, [], []
    for image in sorted(pkgs):
        parent = parents.get(image)
        if parent is None:
            added[image] = pkgs[image]
        elif parent in pkgs:
            added[image] = pkgs[image] - pkgs[parent]
            removed = pkgs[parent] - pkgs[image]
            if removed:
                removals.append({'image': image,
                                 'parent': parent,
                                 'packages': sorted(removed)})
        else:
            skipped.append(image)

    where = collections.defaultdict(set)
    for image, image_pkgs in added.items():
        for pkg in image_pkgs:
            where[pkg].add(image)

    candidates = [{'package': pkg,
                   'images': sorted(images),
                   'suggested_parent': common_parent(images, parents)}
                  for pkg, images in where.items() if len(images) > threshold]
    candidates.sort(key=lambda c: (-len(c['images']), c['package']))

    warnings = []
    for c in candidates:
        if c['suggested_parent']:
            warnings.append(
                '%s is installed by %d images separately; consider '
                'installing it once in %s instead' %
                (c['package'], len(c['images']), c['suggested_parent']))
        else:
            warnings.append(
                '%s is installed by %d images separately, but they have no '
                'common parent image' % (c['package'], len(c['images'])))
    for r in removals:
        warnings.append('%s removes %s, which its parent %s has installed' %
                        (r['image'], ', '.join(r['packages']), r['parent']))
    return {'candidates': candidates,
            'removals': removals,
            'skipped': skipped,
            'warnings': warnings}


def format_report(report):
    lines = []
    if report['candidates']:
        lines.append(
            "Consider moving the following packages to a parent image:")
        for c in report['candidates']:
            lines.append("%s -> %s (%s)" %
                         (c['package'],
                          c['suggested_parent'] or '(no common parent)',
                          ', '.join(c['images'])))
        lines.append('')

    if report['removals']:
        lines.append("Packages removed compared with the parent image:")
        for r in report['removals']:
            lines.append("%s (parent %s): %s" %
                         (r['image'], r['parent'], ', '.join(r['packages'])))
        lines.append('')

    if report['skipped']:
        lines.append("Skipped (parent has no package list): %s" %
                     ', '.join(report['skipped']))
        lines.append('')
    return '\n'.join(lines)


def main():
    # Imported here so the parsing functions can be unit tested on Python
    # versions without ansible-core (see test-requirements.txt).
    from ansible.module_utils.basic import AnsibleModule

    module = AnsibleModule(
        argument_spec=dict(
            dockerfile_dir=dict(type='path', required=True),
            pkgdir=dict(type='path', required=True),
            threshold=dict(type='int', default=10),
        ),
        supports_check_mode=True,
    )
    p = module.params
    for opt in ('dockerfile_dir', 'pkgdir'):
        if not os.path.isdir(p[opt]):
            module.fail_json(msg='%s is not a directory' % p[opt])

    report = analyse(p['dockerfile_dir'], p['pkgdir'], p['threshold'])
    # 'warnings' is reserved for Ansible's own warnings.
    module.exit_json(changed=False,
                     candidates=report['candidates'],
                     removals=report['removals'],
                     skipped=report['skipped'],
                     package_warnings=report['warnings'],
                     report=format_report(report))


if __name__ == '__main__':
    main()
