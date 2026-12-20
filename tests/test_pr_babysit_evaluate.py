"""One-cycle orchestration, with sealed collector replies and a fake Codex subprocess."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from textwrap import dedent
from unittest import mock

from helpers import guard_survivors

SCRIPT = Path(__file__).resolve().parents[1] / 'skills/pr-babysit/scripts/evaluate.py'
SPEC = importlib.util.spec_from_file_location('pr_babysit_evaluate', SCRIPT)
evaluate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(evaluate)

HEAD, BASE, TIP = 'a' * 40, 'b' * 40, 'c' * 40
LINK = 'https://github.com/owner/project/actions/runs/1/job/2'


def setUpModule():
    guard_survivors(__name__)


class EvaluationTest(unittest.TestCase):
    def setUp(self):
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        checkout = self.checkout = tmp_path / 'checkout'
        checkout.mkdir()
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(checkout)
        self.enterContext(mock.patch.dict(os.environ, TMPDIR=str(tmp_path), GH_TOKEN='github-test-secret',
                                          GITHUB_TOKEN='second-github-test-secret',
                                          CODEX_HOME=str(tmp_path / 'untrusted-config')))
        self.enterContext(mock.patch.object(evaluate.shutil, 'which', return_value='/fake/codex'))
        observed = self.observed = {
            'pin': dict(repo='owner/project', pr=7, prUrl='https://github.com/owner/project/pull/7',
                        prRepo='owner/project', prState='OPEN', prBranch='fix', prHead=HEAD, prBaseBranch='main',
                        prBase=BASE, prBaseTip=TIP, branch='fix', head=HEAD, remote='origin', upstreamBranch='fix',
                        pushUrls=['https://github.com/owner/project'], dirty=[], badPushUrl=''),
            'harvest': dict(headSha=HEAD, bots=[{'name': 'copilot'}], comments=[{'commentId': 12, 'body': 'Check x'}],
                            humanWaiting=[], fingerprint='copilot||digest', observedAt='2026-01-01T00:00:00Z'),
            'inventory': dict(contract=2, head=HEAD, baseRef='main', status='red',
                              checks=[dict(link=LINK, attempt='actions:2', bucket='fail')]),
            'answer': dict(summary='A test failed', comments=[dict(id='12', verdict='unclear', evidence='Diff omits x')],
                           checks=[dict(id=LINK, verdict='real', evidence='Test x failed')]),
            'calls': [],
            'after': {},
            'review_after': {'observedAt': '2026-01-01T00:01:00Z'},
            'ci_after': {'observedAt': '2026-01-01T00:01:00Z'},
        }

        def run(argv, *, cwd, env, **kwargs):
            observed['calls'].append((argv, cwd, env, kwargs))
            if argv[0] == 'git':
                if argv[1] == 'rev-parse':
                    value = checkout if '--show-toplevel' in argv else checkout / '.git'
                else:
                    value = BASE if argv[1] == 'merge-base' else '+ change'
                return subprocess.CompletedProcess(argv, 0, f'{value}\n', '')
            if argv[0] == '/fake/codex':
                Path(argv[argv.index('-o') + 1]).write_text(json.dumps(observed['answer']), encoding='utf-8')
                return subprocess.CompletedProcess(argv, 0, '', '')
            name, *args = argv[2:]
            name = Path(name).name
            if name == 'preflight.py':
                assert args == ['--pr', '7', '--repo', 'owner/project']
                count = sum('preflight.py' == Path(call[0][2]).name for call in observed['calls'] if len(call[0]) > 2)
                line = {**observed['pin'], **(observed['after'] if count == 2 else {})}
            elif name == 'harvest.py':
                assert args == ['--repo', 'owner/project', '--pr', '7', '--reviewers', 'copilot', '--auto-run', '']
                count = sum(Path(call[0][2]).name == 'harvest.py' for call in observed['calls'] if len(call[0]) > 2)
                line = {**observed['harvest'], **(observed['review_after'] if count == 2 else {})}
            elif name == 'collect.py' and args[0] == 'inventory':
                assert args[1:] == ['--repo', 'owner/project', '--pr', '7', '--head', HEAD, '--wait-seconds', '0',
                                    '--ignore-check=Custom Bot']
                count = sum(call[0][3:4] == ['inventory'] for call in observed['calls'])
                line = {**observed['inventory'], **(observed['ci_after'] if count == 2 else {})}
            elif name == 'collect.py' and args[0] == 'failures':
                assert args[1:] == ['--repo', 'owner/project', '--pr', '7', '--head', HEAD, f'--check={LINK}']
                detail = Path(env['TMPDIR']) / 'ci.json'
                detail.write_text(json.dumps(dict(head=HEAD, baseRef='main', baseSha=BASE, checks=[
                    dict(link=LINK, attempt='actions:2', bucket='fail', diagnostics=['Test x failed'], log='/private/log')
                ])), encoding='utf-8')
                line = dict(head=HEAD, contract=2, detail=str(detail))
            else:
                self.fail(f'unexpected command {argv}')
            assert cwd == checkout
            assert env['GIT_OPTIONAL_LOCKS'] == '0'
            assert env['GIT_NO_LAZY_FETCH'] == '1'
            assert env['GH_TOKEN'] == 'github-test-secret'
            assert not Path(env['TMPDIR']).is_relative_to(checkout)
            return subprocess.CompletedProcess(argv, 0, json.dumps(evaluate.sealed(line)), '')

        self.enterContext(mock.patch.object(evaluate.subprocess, 'run', run))


    def invoke(self):
        out = StringIO()
        with redirect_stdout(out):
            code = evaluate.main(['--repo', 'owner/project', '--pr', '7', '--reviewers', 'copilot',
                                  '--ignore-check', 'Custom Bot'])
        assert not list(self.checkout.iterdir())
        return code, json.loads(out.getvalue())


    def judge_calls(self):
        observed = self.observed
        return [call for call in observed['calls'] if call[0][0] == '/fake/codex']

    def test_collects_and_evaluates_once_without_write_tools_or_credentials(self):
        observed, checkout, invoke = self.observed, self.checkout, self.invoke
        code, report = invoke()
        assert code == 0
        assert (report['status'], report['head'], report['base'], report['baseTip'], report['mergeBase']) == (
            'evaluated', HEAD, BASE, TIP, BASE)
        assert report['evaluation'] == observed['answer']
        assert report['bots'] == [{'name': 'copilot'}]
        [(argv, cwd, env, options)] = self.judge_calls()
        assert not cwd.is_relative_to(checkout)
        assert argv[:5] == ['/fake/codex', '-a', 'never', 'exec', '--sandbox']
        assert argv[5] == 'read-only'
        assert '--ephemeral' in argv and '--ignore-user-config' in argv
        assert 'web_search="disabled"' in argv
        assert 'sandbox_workspace_write.network_access=false' in argv
        assert {'shell_tool', 'apps', 'plugins', 'hooks'} <= {
            value for flag, value in zip(argv, argv[1:]) if flag == '--disable'}
        assert Path(env['HOME']).parent == cwd
        assert set(env) <= {'PATH', 'LANG', 'SYSTEMROOT', 'WINDIR', 'HOME', 'USERPROFILE', 'CODEX_HOME',
                            'TMPDIR', 'TEMP', 'TMP', 'DBUS_SESSION_BUS_ADDRESS', 'XDG_RUNTIME_DIR'}
        assert 'Check x' in options['input'] and 'Test x failed' in options['input']
        assert '/private/log' not in options['input']
        assert 'github-test-secret' not in options['input']

    def test_reports_linkless_checks_as_unclassified(self):
        checks = self.observed['inventory']['checks']
        checks.extend([
            dict(name='Build', link='', attempt=None, bucket='fail'),
            dict(name='Build', link=None, attempt=None, bucket='cancel'),
        ])
        code, report = self.invoke()
        assert code == 0 and report['status'] == 'evaluated'
        linked, failed, cancelled = report['evaluation']['checks']
        assert linked == self.observed['answer']['checks'][0]
        assert (failed['id'], cancelled['id']) == ('ci-inventory:2', 'ci-inventory:3')
        for row in (failed, cancelled):
            assert row['verdict'] == 'unclassified'
            assert 'Build: no check link' in row['evidence']

    def test_prompt_identifies_exact_expected_ids(self):
        self.observed['inventory']['checks'].extend([
            dict(name='Build', link='', attempt=None, bucket='fail'),
        ])
        self.observed['inventory']['checks'][0]['aliases'] = [LINK + '?attempt=2']
        code, report = self.invoke()
        assert code == 0 and report['status'] == 'evaluated'
        [(_, _, _, options)] = self.judge_calls()
        prompt, payload = options['input'].split('\n\n', 1)
        assert 'Copy each ID verbatim' in prompt
        assert json.loads(payload)['expected_ids'] == {'comments': ['12'], 'checks': [LINK]}

    def test_check_id_mismatch_explains_missing_and_extra_rows(self):
        row = dict(id=LINK, verdict='real', evidence='Test failed')
        for rows, missing, unexpected in (
                ([], [LINK], []),
                ([{**row, 'id': 'actions:2'}], [LINK], ['actions:2']),
                ([row, row], [], [LINK]),
                ([row, {**row, 'id': 'ci-inventory:2'}], [], ['ci-inventory:2'])):
            with self.subTest(rows=rows):
                self.observed['answer']['checks'] = rows
                self.observed['calls'].clear()
                code, report = self.invoke()
                assert code == 2 and report['status'] == 'evaluation-failed'
                assert 'each observed ID in checks exactly once' in report['error']
                assert f'missing={json.dumps(missing)}' in report['error']
                assert f'unexpected or repeated={json.dumps(unexpected)}' in report['error']
                assert 'evaluation' not in report

    def test_discards_judgment_if_pin_changes(self):
        for after in ({'prHead': 'd' * 40}, {'prBaseTip': 'd' * 40}, {'prState': 'CLOSED'},
                      {'dirty': [' M source.c']}):
            with self.subTest(after=after):
                self.observed['after'] = after
                self.observed['calls'].clear()
                code, report = self.invoke()
                assert code == 2 and report['status'] == 'stale'
                assert report['head'] == HEAD and 'evaluation' not in report

    def test_reuses_saved_codex_login_and_keyring_with_other_credentials_present(self):
        self.enterContext(mock.patch.dict(os.environ, CODEX_API_KEY='unused', OPENAI_API_KEY='unused',
                                          DBUS_SESSION_BUS_ADDRESS='unix:path=/fixture/bus', XDG_RUNTIME_DIR='/fixture'))
        code, report = self.invoke()
        assert code == 0 and report['status'] == 'evaluated'
        [(argv, cwd, env, _)] = self.judge_calls()
        for key in ('CODEX_HOME', 'DBUS_SESSION_BUS_ADDRESS', 'XDG_RUNTIME_DIR'):
            assert env[key] == os.environ[key]
        assert Path(env['HOME']).parent == cwd
        assert '--ignore-user-config' in argv and 'cli_auth_credentials_store="auto"' in argv
        assert {'CODEX_API_KEY', 'OPENAI_API_KEY', 'GH_TOKEN', 'GITHUB_TOKEN'}.isdisjoint(env)

    def test_refuses_saved_codex_home_inside_target(self):
        os.environ['CODEX_HOME'] = str(self.checkout / '.codex')
        code, report = self.invoke()
        assert code == 2 and 'CODEX_HOME is inside' in report['error']
        assert not self.judge_calls()

    def test_discards_judgment_if_review_evidence_changes_on_same_head(self):
        for update in ({'fingerprint': 'copilot||new-comment'}, {'comments': []},
                       {'humanWaiting': [{'id': 42}]}, {'bots': [{'name': 'copilot', 'state': 'reviewed'}]}):
            with self.subTest(update=update):
                self.observed['review_after'] = update
                self.observed['calls'].clear()
                code, report = self.invoke()
                assert code == 2 and report['status'] == 'stale'
                assert report['reason'] == 'PR review evidence changed'
                assert report['head'] == HEAD and 'evaluation' not in report
                assert len(self.judge_calls()) == 1

    def test_discards_judgment_if_ci_is_rerun_on_same_head(self):
        self.observed['ci_after'] = {'checks': [dict(link=LINK, attempt='actions:3', bucket='fail')]}
        code, report = self.invoke()
        assert code == 2 and report['status'] == 'stale'
        assert report['reason'] == 'PR CI inventory changed'
        assert report['head'] == HEAD and 'evaluation' not in report

    def test_rejects_judgment_for_unobserved_comment(self):
        observed, invoke = self.observed, self.invoke
        observed['answer']['comments'][0]['id'] = '13'
        code, report = invoke()
        assert code == 2 and 'each observed ID in comments exactly once' in report['error']
        assert 'evaluation' not in report

    def test_human_comment_holds_judgment(self):
        observed, invoke = self.observed, self.invoke
        observed['harvest']['humanWaiting'] = [{'id': 42}]
        code, report = invoke()
        assert code == 0 and report['status'] == 'human-review-pending'
        assert report['humanWaiting'] == [{'id': 42}]
        assert not self.judge_calls()

    def test_refuses_collector_contract_skew(self):
        observed, invoke = self.observed, self.invoke
        observed['inventory']['contract'] += 1
        code, report = invoke()
        assert code == 2 and 'contract changed' in report['error']
        assert not self.judge_calls()

    def test_refuses_scratch_inside_target(self):
        observed, checkout, invoke = self.observed, self.checkout, self.invoke
        os.environ['TMPDIR'] = str(checkout)
        code, report = invoke()
        assert code == 2 and 'temporary directory is inside' in report['error']
        assert all(call[0][0] == 'git' for call in observed['calls'])


@unittest.skipIf(os.name == 'nt', 'fixture uses executable shebang stubs')
class CollectorIntegration(unittest.TestCase):
    def test_real_collectors_with_read_only_github_fixture(self):
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory()))

        checkout = tmp_path / 'checkout'
        checkout.mkdir()
        env = {**os.environ, 'PATH': str(tmp_path) + os.pathsep + os.environ['PATH'],
               'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1', 'TMPDIR': str(tmp_path),
               'CODEX_HOME': str(tmp_path / 'codex-home'), 'GH_TOKEN': 'fixture-gh-token'}

        def git(*args):
            return subprocess.check_output(['git', *args], cwd=checkout, env=env, text=True).strip()

        git('init', '-q', '-b', 'fix')
        git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.org',
            'commit', '-q', '--allow-empty', '-m', 'base')
        base = git('rev-parse', 'HEAD')
        (checkout / 'readme').write_text('change\n', encoding='utf-8')
        git('add', 'readme')
        git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.org', 'commit', '-qm', 'change')
        head = git('rev-parse', 'HEAD')
        git('remote', 'add', 'origin', 'https://github.com/owner/project.git')
        git('update-ref', 'refs/remotes/origin/fix', head)
        git('branch', '--set-upstream-to=origin/fix')

        def executable(name, body):
            path = tmp_path / name
            path.write_text(f'#!{sys.executable}\n' + dedent(body), encoding='utf-8')
            path.chmod(0o700)

        executable('gh', f"""
    import json
    import sys
    a = sys.argv[1:]
    if a[:3] == ['pr', 'view', '7']:
        answer = dict(headRefName='fix', headRefOid={head!r}, baseRefOid={base!r}, baseRefName='main',
                      headRepositoryOwner={{'login': 'owner'}}, headRepository={{'name': 'project'}},
                      author={{'login': 'contributor'}}, url='https://github.com/owner/project/pull/7',
                      state='OPEN', mergeable='MERGEABLE')
    elif a[:3] == ['pr', 'checks', '7']:
        answer = [dict(name='Build', workflow='CI', bucket='pending', link='')]
    elif a == ['api', 'repos/{{owner}}/{{repo}}/git/ref/heads/main']:
        answer = dict(ref='refs/heads/main', object={{'type': 'commit', 'sha': {base!r}}})
    elif a[:2] == ['api', 'graphql']:
        assert 'query' in a[3] and 'mutation' not in a[3], a
        answer = {{'data': {{'viewer': {{'login': 'operator'}}, 'repository': {{'pullRequest': {{
            'reviewThreads': {{'nodes': [], 'pageInfo': {{'hasNextPage': False}}}}
        }}}}}}}}
    elif a[:3] == ['api', '--paginate', '--slurp']:
        assert len(a) == 4, a
        if '/actions/runs?' in a[3]:
            answer = [{{'workflow_runs': []}}]
        else:
            assert '/issues/7/comments?' in a[3] or '/pulls/7/reviews?' in a[3] or '/pulls/7/comments?' in a[3], a
            answer = [[]]
    else:
        raise AssertionError(a)
    print(json.dumps(answer))
    """)
        executable('codex', """
    import json
    import os
    import sys
    from pathlib import Path
    assert 'GH_TOKEN' not in os.environ
    assert '+change' in sys.stdin.read()
    Path(sys.argv[sys.argv.index('-o') + 1]).write_text(json.dumps(
        dict(summary='Build pending', comments=[], checks=[])))
    """)
        index = (checkout / '.git/index').read_bytes()
        result = subprocess.run([sys.executable, str(SCRIPT), '--repo', 'owner/project', '--pr', '7',
                                 '--reviewers', 'copilot'], cwd=checkout, env=env, capture_output=True, text=True)
        assert result.returncode == 0, (result.stdout, result.stderr)
        report = json.loads(result.stdout)
        assert report['status'] == 'evaluated'
        assert report['head'] == head and report['base'] == base
        assert report['ci']['status'] == 'running'
        assert (checkout / '.git/index').read_bytes() == index
        assert git('status', '--porcelain') == ''
