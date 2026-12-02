"""Offline regression cases use dummy resources/credentials; no cluster operations."""
import contextlib
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import unittest

from check_manifest import InputError, check, load_documents, main, matches, positive_quantity, result_code

HERE = Path(__file__).resolve().parent


def fixture():
    return load_documents(HERE / 'deploy-hardened.yaml')


def deployment(docs):
    return next(d for d in docs if d['kind'] == 'Deployment')


def pod(docs):
    return deployment(docs)['spec']['template']['spec']


def policy(docs):
    return next(d for d in docs if d['kind'] == 'NetworkPolicy')


def status(docs, code, contains=None):
    rows = [r for r in check(docs) if r.code == code and (contains is None or contains in r.resource)]
    assert len(rows) == 1, (code, rows)
    return rows[0].status


class ManifestTests(unittest.TestCase):
    def test_reference_keeps_environment_unknown(self):
        rows = check(fixture())
        self.assertFalse(any(r.status == 'fail' for r in rows))
        self.assertEqual(result_code(rows), 3)
        self.assertEqual({r.code for r in rows if r.status == 'review'},
                         {'image_digest', 'runtime_network', 'runtime_identity', 'artifact_trust'})

    def test_naive_is_failure_not_a_score(self):
        rows = check(load_documents(HERE / 'deploy-naive.yaml'))
        self.assertEqual(result_code(rows), 1)
        self.assertIn('literal_credentials', {r.code for r in rows if r.status == 'fail'})

    def test_container_false_overrides_pod_true(self):
        docs = fixture()
        pod(docs)['containers'][0]['securityContext']['runAsNonRoot'] = False
        self.assertEqual(status(docs, 'nonroot'), 'fail')

    def test_effective_root_uid_fails(self):
        docs = fixture()
        pod(docs)['containers'][0]['securityContext']['runAsUser'] = 0
        self.assertEqual(status(docs, 'nonroot'), 'fail')

    def test_seccomp_override_is_respected(self):
        docs = fixture()
        pod(docs)['containers'][0]['securityContext']['seccompProfile'] = {'type': 'Unconfined'}
        self.assertEqual(status(docs, 'seccomp'), 'fail')
        pod(docs)['containers'][0]['securityContext']['seccompProfile'] = {'type': 'Localhost', 'localhostProfile': 'custom.json'}
        self.assertEqual(status(docs, 'seccomp'), 'review')

    def test_init_container_included(self):
        docs = fixture()
        pod(docs)['initContainers'] = [{'name': 'setup', 'image': 'example.com/init:latest', 'securityContext': {'privileged': True}}]
        self.assertEqual(status(docs, 'privileged', 'initContainer:setup'), 'fail')
        self.assertEqual(status(docs, 'resource_limits', 'initContainer:setup'), 'fail')

    def test_readded_capability_fails(self):
        docs = fixture()
        pod(docs)['containers'][0]['securityContext']['capabilities']['add'] = ['NET_ADMIN']
        self.assertEqual(status(docs, 'capabilities'), 'fail')

    def test_sa_inheritance_and_pod_override(self):
        docs = fixture()
        del pod(docs)['automountServiceAccountToken']
        self.assertEqual(status(docs, 'token_automount'), 'pass')
        pod(docs)['automountServiceAccountToken'] = True
        self.assertEqual(status(docs, 'token_automount'), 'fail')

    def test_missing_sa_is_unknown(self):
        docs = [d for d in fixture() if d['kind'] != 'ServiceAccount']
        del pod(docs)['automountServiceAccountToken']
        self.assertEqual(status(docs, 'token_automount'), 'review')

    def test_projected_identity_does_not_disappear(self):
        docs = fixture()
        pod(docs)['volumes'].append({'name': 'identity', 'projected': {'sources': [{'serviceAccountToken': {'audience': 'demo', 'path': 'token'}}]}})
        self.assertEqual(status(docs, 'token_automount'), 'pass')
        self.assertEqual(status(docs, 'projected_token'), 'review')

    def test_host_access_is_not_silent(self):
        docs = fixture()
        pod(docs)['hostNetwork'] = True
        pod(docs)['volumes'].append({'name': 'host', 'hostPath': {'path': '/dummy'}})
        self.assertEqual(status(docs, 'hostNetwork'), 'fail')
        self.assertEqual(status(docs, 'host_path'), 'fail')

    def test_image_digest_syntax_and_placeholder(self):
        docs = fixture()
        for image, expected in [('example.com/gw@sha256:abcd', 'fail'),
                                ('example.com/gw@sha256:' + '0'*64, 'review'),
                                ('example.com/gw@sha256:' + 'a'*64, 'pass')]:
            with self.subTest(image=image):
                pod(docs)['containers'][0]['image'] = image
                self.assertEqual(status(docs, 'image_digest'), expected)
                self.assertEqual(status(docs, 'artifact_trust'), 'review')

    def test_limits_must_have_both_positive_values(self):
        docs = fixture()
        for limits in [{}, {'cpu': '1'}, {'cpu': '0', 'memory': '1Gi'}, {'cpu': True, 'memory': '1Gi'}, {'cpu': '2', 'memory': '-1Gi'}]:
            with self.subTest(limits=limits):
                pod(docs)['containers'][0]['resources']['limits'] = limits
                self.assertEqual(status(docs, 'resource_limits'), 'fail')
        for value in ['500m', '1Gi', 1, '1e3', '.5', '100Mi']:
            self.assertTrue(positive_quantity(value), value)
        for value in [False, 'NaN', 'Infinity', '0m', '-2', '123oops', '1ki', '1e999']:
            self.assertFalse(positive_quantity(value), value)

    def test_secret_reference_is_not_no_environment_secret(self):
        docs = fixture()
        pod(docs)['containers'][0]['env'] = [{'name': 'OPENAI_API_KEY', 'valueFrom': {'secretKeyRef': {'name': 'dummy', 'key': 'key'}}}]
        self.assertEqual(status(docs, 'literal_credentials'), 'pass')
        self.assertEqual(status(docs, 'environment_credentials'), 'review')

    def test_wrong_namespace_and_selector_do_not_protect_gateway(self):
        for mutation in ('namespace', 'selector'):
            docs = fixture()
            if mutation == 'namespace':
                policy(docs)['metadata']['namespace'] = 'unrelated'
            else:
                policy(docs)['spec']['podSelector'] = {'matchLabels': {'app': 'unrelated'}}
            self.assertEqual(status(docs, 'egress_selected'), 'fail')

    def test_selector_expressions(self):
        for op, vals, labels, expected in [('In', ['gw'], {'app': 'gw'}, True),
                                         ('NotIn', ['gw'], {}, True),
                                         ('Exists', [], {'app': ''}, True),
                                         ('DoesNotExist', [], {'app': 'gw'}, False)]:
            with self.subTest(op=op):
                self.assertEqual(matches({'matchExpressions': [{'key': 'app', 'operator': op, 'values': vals}]}, labels), expected)
        with self.assertRaises(InputError):
            matches({'matchExpressions': [{'key': 'app', 'operator': 'In'}]}, {})

    def test_selected_allow_all_overrides_other_restrictive_policy(self):
        docs = fixture()
        extra = deepcopy(policy(docs))
        extra['metadata']['name'] = 'accidental-open'
        extra['spec']['egress'] = [{}]
        docs.append(extra)
        self.assertEqual(status(docs, 'egress_targets'), 'fail')

    def test_port_only_rule_still_allows_all_destinations(self):
        docs = fixture()
        policy(docs)['spec']['egress'] = [{'ports': [{'port': 443}]}]
        self.assertEqual(status(docs, 'egress_targets'), 'fail')

    def test_all_ip_destinations_are_detected(self):
        docs = fixture()
        for cidr in ['0.0.0.0/0', '::/0']:
            policy(docs)['spec']['egress'] = [{'to': [{'ipBlock': {'cidr': cidr}}]}]
            self.assertEqual(status(docs, 'egress_targets'), 'fail')
        policy(docs)['spec']['egress'] = [{'to': [{'ipBlock': {'cidr': '10.0.0.0/8'}}]}]
        self.assertEqual(status(docs, 'egress_targets'), 'review')

    def test_inferred_egress_and_empty_rules(self):
        docs = fixture()
        del policy(docs)['spec']['policyTypes']
        self.assertEqual(status(docs, 'egress_selected'), 'pass')
        policy(docs)['spec']['egress'] = []
        self.assertEqual(status(docs, 'egress_selected'), 'fail')
        policy(docs)['spec']['policyTypes'] = ['Egress']
        self.assertEqual(status(docs, 'egress_targets'), 'pass')
        self.assertEqual(status(docs, 'runtime_network'), 'review')

    def test_namespace_default_is_consistent(self):
        docs = fixture()
        for d in docs:
            del d['metadata']['namespace']
        rows = check(docs, 'demo')
        self.assertEqual(next(r.status for r in rows if r.code == 'egress_selected'), 'pass')
        self.assertTrue(all(r.resource.startswith('demo/') for r in rows))

    def test_no_deployment_never_passes(self):
        self.assertEqual(result_code(check([])), 1)
        self.assertEqual(result_code(check([{'kind': 'StatefulSet', 'metadata': {'name': 'unsupported'}}])), 1)

    def test_duplicate_resource_is_rejected(self):
        docs = fixture()
        docs.append(deepcopy(policy(docs)))
        with self.assertRaises(InputError):
            check(docs)

    def test_parser_rejects_ambiguous_yaml(self):
        for raw in ['kind: Deployment\nkind: Pod\n', 'x: &a 1\ny: *a\n', 'x: [\n', '[]\n']:
            with self.subTest(raw=raw), tempfile.TemporaryDirectory() as temp:
                p = Path(temp)/'input.yaml'; p.write_text(raw)
                with self.assertRaises(InputError):
                    load_documents(p)

    def test_invalid_structure_fails_cleanly(self):
        docs = fixture()
        pod(docs)['volumes'].append('invalid')
        with self.assertRaises(InputError):
            check(docs)

    def test_cli_exit_codes_json_and_no_credential_values(self):
        for name, expected in [('deploy-naive.yaml', 1), ('deploy-hardened.yaml', 3)]:
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = main([str(HERE/name), '--json'])
            self.assertEqual(code, expected)
            result = json.loads(output.getvalue())
            self.assertEqual(result['scope'], 'static-manifest-subset')
            self.assertEqual(sum(result['counts'].values()), len(result['findings']))
            self.assertNotIn('sk-...', output.getvalue())
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)/'bad.yaml'; p.write_text('API_KEY: [dummy-sensitive-value\n')
            output = io.StringIO()
            with contextlib.redirect_stderr(output):
                self.assertEqual(main([str(p)]), 2)
            self.assertNotIn('dummy-sensitive-value', output.getvalue())


if __name__ == '__main__':
    unittest.main()
