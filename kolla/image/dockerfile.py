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

"""Parse the instructions of a Dockerfile."""

import re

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
