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

from oslotest import base

from kolla.image import dockerfile


class InstructionsTest(base.BaseTestCase):

    def test_instructions(self):
        self.assertEqual(
            [('FROM', 'kolla/base:master AS builder'),
             ('RUN', 'mkdir -p /wheels && true'),
             ('FROM', 'kolla/openstack-base:master'),
             ('COPY', '--from=builder /wheels /wheels')],
            list(dockerfile.instructions(
                'FROM kolla/base:master AS builder\n'
                '\n'
                '# A comment\n'
                'RUN mkdir -p /wheels \\\n'
                '    && true\n'
                'from kolla/openstack-base:master\n'
                'COPY --from=builder /wheels /wheels\n')))

    def test_continuation_line(self):
        self.assertEqual(
            [('FROM', 'kolla/nova-base:master'),
             ('RUN', 'python3 -c " from oslo_config import cfg"')],
            list(dockerfile.instructions(
                'FROM kolla/nova-base:master\n'
                'RUN python3 -c "\\\n'
                'from oslo_config import cfg"\n')))

    def test_comment_and_empty_line_in_continuation(self):
        self.assertEqual(
            [('RUN', 'true && false')],
            list(dockerfile.instructions(
                'RUN true \\\n'
                '# FROM kolla/not-a-parent:master\n'
                '\n'
                '    && false\n')))

    def test_heredoc(self):
        self.assertEqual(
            [('FROM', 'kolla/nova-base:master'),
             ('RUN', '<<EOF'),
             ('COPY', '<<-"END" /etc/foo'),
             ('USER', 'nova')],
            list(dockerfile.instructions(
                'FROM kolla/nova-base:master\n'
                'RUN <<EOF\n'
                'FROM kolla/not-a-parent:master\n'
                'EOF\n'
                'COPY <<-"END" /etc/foo\n'
                '\tFROM kolla/not-a-parent-either:master\n'
                '\tEND\n'
                'USER nova\n')))
