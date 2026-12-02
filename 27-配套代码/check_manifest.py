"""第 27 讲：有限范围的 Kubernetes 清单静态检查；不连接集群。

结果为 pass / fail / review。退出码：0 无失败及待验证；1 有失败；
2 输入/解析错误；3 仅有通过及待验证。它不是部署认证或完整 Schema 验证器。
"""
import argparse
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation
import ipaddress
import json
from pathlib import Path
import re
import sys

MAX_BYTES = 1024 * 1024
MAX_DOCS = 128
SECRET_HINT = re.compile(r"(?:KEY|TOKEN|SECRET|PASSWORD|CREDENTIALS?)$|^(?:DATABASE|DB)_URL$", re.I)
DIGEST = re.compile(r"[^\s@]+@sha256:([0-9a-f]{64})")
QUANTITY = re.compile(r"([+]?(?:\d+(?:\.\d*)?|\.\d+))((?:[eE][+-]?\d+)|(?:[numkKMGTPE]i?)|(?:Ki))?")


class InputError(ValueError):
    """Messages deliberately omit user-supplied values and YAML snippets."""


@dataclass(frozen=True)
class Finding:
    status: str
    resource: str
    code: str
    item: str
    detail: str = ""


def mapping(value, field):
    if not isinstance(value, dict):
        raise InputError(field + ' 必须为映射')
    return value


def sequence(value, field):
    if not isinstance(value, list):
        raise InputError(field + ' 必须为列表')
    return value


def string(value, field):
    if not isinstance(value, str) or not value or len(value) > 253 or any(ord(c) < 32 for c in value):
        raise InputError(field + ' 必须为有效字符串')
    return value


def labels(value):
    result = mapping(value, 'labels')
    if any(not isinstance(k, str) or not isinstance(v, str) for k, v in result.items()):
        raise InputError('labels 必须使用字符串键和值')
    return result


def matches(selector, pod_labels):
    """Kubernetes LabelSelector subset: matchLabels and four standard expressions."""
    selector = mapping(selector, 'podSelector')
    if set(selector) - {'matchLabels', 'matchExpressions'}:
        raise InputError('podSelector 含未支持字段')
    expected = labels(selector.get('matchLabels', {}))
    result = all(k in pod_labels and pod_labels[k] == v for k, v in expected.items())
    for exp in sequence(selector.get('matchExpressions', []), 'matchExpressions'):
        exp = mapping(exp, 'matchExpression')
        key = string(exp.get('key'), 'matchExpression.key')
        op = exp.get('operator')
        vals = sequence(exp.get('values', []), 'matchExpression.values')
        if any(not isinstance(x, str) for x in vals) or set(exp) - {'key', 'operator', 'values'}:
            raise InputError('matchExpression 格式不受支持')
        if op in ('In', 'NotIn') and vals:
            hit = key in pod_labels and pod_labels[key] in vals
            result = result and (hit if op == 'In' else not hit)
        elif op in ('Exists', 'DoesNotExist') and not vals:
            result = result and ((key in pod_labels) if op == 'Exists' else (key not in pod_labels))
        else:
            raise InputError('matchExpression 操作符或 values 不合法')
    return result


def positive_quantity(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return False
    s = str(value)
    if len(s) > 64:
        return False
    m = QUANTITY.fullmatch(s)
    if not m:
        return False
    # This is a deliberately small quantity subset, not Kubernetes rounding semantics.
    suffix = m[2] or ''
    if suffix and not re.fullmatch(r'[eE][+-]?\d+', suffix) and suffix not in {
        'n', 'u', 'm', 'k', 'M', 'G', 'T', 'P', 'E', 'Ki', 'Mi', 'Gi', 'Ti', 'Pi', 'Ei'
    }:
        return False
    try:
        n = Decimal(m[1])
        return n.is_finite() and n > 0 and (not suffix.startswith(('e', 'E')) or suffix == 'E' or abs(int(suffix[1:])) <= 18)
    except (InvalidOperation, ValueError):
        return False


def effective(container, pod, key):
    return container[key] if key in container else pod.get(key)


def load_documents(path):
    try:
        import yaml
        from yaml.tokens import AliasToken, AnchorToken
    except ImportError:
        raise InputError('缺少 PyYAML；依赖版本见 requirements.txt') from None

    class UniqueLoader(yaml.SafeLoader):
        pass

    def unique_mapping(loader, node, deep=False):
        # Reject duplicate keys and YAML merge keys; do not silently change security intent.
        seen = set()
        for key_node, _ in node.value:
            if key_node.tag == 'tag:yaml.org,2002:merge':
                raise InputError('示例不接受 YAML 合并键')
            key = loader.construct_object(key_node, deep=deep)
            if not isinstance(key, str) or key in seen:
                raise InputError('清单含重复键或非字符串键')
            seen.add(key)
        return yaml.SafeLoader.construct_mapping(loader, node, deep=deep)

    UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, unique_mapping)
    try:
        with Path(path).open('rb') as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise InputError('清单超过 1 MiB 示例输入上限')
        data = raw.decode('utf-8')
        for token in yaml.scan(data):
            if isinstance(token, (AliasToken, AnchorToken)):
                raise InputError('请先展开 YAML 锚点和别名再检查')
        docs = []
        for doc in yaml.load_all(data, Loader=UniqueLoader):
            if doc is not None:
                docs.append(mapping(doc, '文档'))
            if len(docs) > MAX_DOCS:
                raise InputError('文档数量超过示例上限')
        return docs
    except (OSError, UnicodeError, yaml.YAMLError, RecursionError):
        raise InputError('无法读取或解析清单；请在本地检查格式，输出不回显原文') from None


def check(docs, default_namespace='default'):
    string(default_namespace, '默认命名空间')
    docs = sequence(docs, 'docs')
    rows, deployments, policies, accounts, identities = [], [], [], {}, set()

    def add(status, resource, code, item, detail=''):
        rows.append(Finding(status, resource, code, item, detail))

    for doc in docs:
        doc = mapping(doc, '文档')
        kind = string(doc.get('kind'), 'kind')
        meta = mapping(doc.get('metadata', {}), 'metadata')
        name = string(meta.get('name'), 'metadata.name')
        ns = string(meta.get('namespace', default_namespace), 'metadata.namespace')
        resource = f'{ns}/{name}'
        identity = (kind, ns, name)
        if identity in identities:
            raise InputError('同批输入含重复的资源标识，请提供最终渲染清单')
        identities.add(identity)
        if kind == 'Deployment':
            deployments.append((doc, resource, ns))
        elif kind == 'NetworkPolicy':
            spec = mapping(doc.get('spec'), 'NetworkPolicy.spec')
            matches(spec.get('podSelector'), {})  # Validate even a currently unmatched selector.
            types = spec.get('policyTypes')
            rules = sequence(spec.get('egress', []), 'egress')
            if types is None:
                types = ['Ingress'] + (['Egress'] if rules else [])
            if not isinstance(types, list) or not types or any(t not in ('Ingress', 'Egress') for t in types):
                raise InputError('policyTypes 不合法')
            policies.append((resource, ns, spec, types, rules))
        elif kind == 'ServiceAccount':
            accounts[(ns, name)] = doc
        else:
            add('review', resource, 'unsupported_resource', '该资源不在示例检查范围内', kind)

    if not deployments:
        add('fail', '输入', 'no_deployment', '未找到可检查的 Deployment')

    for doc, resource, ns in deployments:
        spec = mapping(doc.get('spec'), 'Deployment.spec')
        template = mapping(spec.get('template'), 'template')
        pod_labels = labels(mapping(template.get('metadata', {}), 'template.metadata').get('labels', {}))
        pod = mapping(template.get('spec'), 'Pod.spec')
        psc = mapping(pod.get('securityContext', {}), 'Pod.securityContext')
        sa_name = string(pod.get('serviceAccountName', 'default'), 'serviceAccountName')
        sa = accounts.get((ns, sa_name))
        if 'automountServiceAccountToken' in pod:
            auto = pod['automountServiceAccountToken']
        elif sa is not None:
            auto = sa.get('automountServiceAccountToken', True)
        else:
            auto = None
        add('pass' if auto is False else 'review' if auto is None else 'fail', resource,
            'token_automount', '关闭默认 ServiceAccount 令牌挂载',
            '显式投射令牌与实际 RBAC 仍需另行核对')
        for flag in ('hostNetwork', 'hostPID', 'hostIPC'):
            add('pass' if pod.get(flag, False) is False else 'fail', resource, flag,
                '不启用 ' + flag)
        volumes = [mapping(v, 'volume') for v in sequence(pod.get('volumes', []), 'volumes')]
        if any('hostPath' in v for v in volumes):
            add('fail', resource, 'host_path', '示例基线不允许 hostPath 挂载')
        projected = any('serviceAccountToken' in s for v in volumes for s in
                        sequence(mapping(v.get('projected', {}), 'projected').get('sources', []), 'sources')
                        if isinstance(s, dict))
        if projected:
            add('review', resource, 'projected_token', '核对显式投射令牌的受众、权限、有效期与用途')
        containers = sequence(pod.get('containers'), 'containers')
        if not containers:
            raise InputError('Deployment 必须包含普通容器')
        all_containers = [('container', c) for c in containers]
        all_containers += [('initContainer', c) for c in sequence(pod.get('initContainers', []), 'initContainers')]
        for group, c in all_containers:
            c = mapping(c, group)
            cname = string(c.get('name'), 'container.name')
            target = f'{resource}/{group}:{cname}'
            sc = mapping(c.get('securityContext', {}), 'container.securityContext')
            image = c.get('image', '')
            match = DIGEST.fullmatch(image) if isinstance(image, str) else None
            state = 'fail' if match is None else 'review' if match[1] == '0' * 64 else 'pass'
            add(state, target, 'image_digest', '镜像使用完整 SHA-256 摘要',
                '零摘要是占位值；摘要形式通过不代表制品存在、可信或已验证签名')
            nonroot = effective(sc, psc, 'runAsNonRoot') is True
            uid = effective(sc, psc, 'runAsUser')
            nonroot = nonroot and (uid is None or (type(uid) is int and uid > 0))
            add('pass' if nonroot else 'fail', target, 'nonroot', '有效配置要求非 root')
            add('pass' if sc.get('privileged', False) is False else 'fail', target, 'privileged', '不启用特权容器')
            add('pass' if sc.get('readOnlyRootFilesystem') is True else 'fail', target, 'readonly', '根文件系统只读')
            add('pass' if sc.get('allowPrivilegeEscalation') is False else 'fail', target, 'escalation', '禁止额外提权')
            caps = mapping(sc.get('capabilities', {}), 'capabilities')
            drops = sequence(caps.get('drop', []), 'capabilities.drop')
            added = sequence(caps.get('add', []), 'capabilities.add')
            add('pass' if 'ALL' in drops and not added else 'fail', target, 'capabilities', '丢弃全部权能且不重新添加')
            seccomp = effective(sc, psc, 'seccompProfile')
            seccomp = mapping(seccomp, 'seccompProfile') if seccomp is not None else {}
            state = 'pass' if seccomp.get('type') == 'RuntimeDefault' else 'review' if seccomp.get('type') == 'Localhost' else 'fail'
            add(state, target, 'seccomp', '显式配置 seccomp 策略', 'Localhost 策略内容需要另外审核')
            plain, injected = False, False
            for e in sequence(c.get('env', []), 'env'):
                e = mapping(e, 'env item')
                name = string(e.get('name'), 'env.name')
                plain = plain or bool(SECRET_HINT.search(name) and 'value' in e)
                ref = mapping(e.get('valueFrom', {}), 'valueFrom')
                injected = injected or 'secretKeyRef' in ref
            add('fail' if plain else 'pass', target, 'literal_credentials', '未发现命名规则覆盖的明文凭证变量',
                '只检查变量名模式，不证明清单没有其他敏感材料；不回显变量值')
            if injected or c.get('envFrom'):
                add('review', target, 'environment_credentials', '核对环境变量注入范围及子进程、日志和轮换行为')
            limits = mapping(mapping(c.get('resources', {}), 'resources').get('limits', {}), 'limits')
            add('pass' if all(positive_quantity(limits.get(k)) for k in ('cpu', 'memory')) else 'fail',
                target, 'resource_limits', '声明有效正数 CPU 与内存上限',
                '仅验证支持的数量格式，不判断业务容量是否合适')

        selected = [(pn, ps, rules) for pn, pns, ps, types, rules in policies
                    if pns == ns and 'Egress' in types and matches(ps['podSelector'], pod_labels)]
        add('pass' if selected else 'fail', resource, 'egress_selected', '存在选中该 Pod 的 Egress 策略')
        if selected:
            broad, unknown = False, False
            for _, _, rules in selected:
                for rule in rules:
                    rule = mapping(rule, 'egress rule')
                    if set(rule) - {'to', 'ports'}:
                        unknown = True
                    peers = sequence(rule.get('to', []), 'egress.to')
                    if not peers:
                        broad = True  # Even with ports: all destinations on those ports.
                    for peer in peers:
                        peer = mapping(peer, 'egress peer')
                        if not peer or set(peer) - {'ipBlock', 'namespaceSelector', 'podSelector'}:
                            unknown = True
                            continue
                        if 'ipBlock' in peer:
                            block = mapping(peer['ipBlock'], 'ipBlock')
                            try:
                                net = ipaddress.ip_network(block.get('cidr', ''), strict=True)
                            except ValueError:
                                raise InputError('ipBlock.cidr 不合法') from None
                            if net.prefixlen == 0 and not block.get('except'):
                                broad = True
                            unknown = True  # CIDR combinations/exceptions need policy-specific analysis.
                        for selector in ('namespaceSelector', 'podSelector'):
                            if selector in peer:
                                matches(peer[selector], {})
                        if 'namespaceSelector' in peer and not peer['namespaceSelector'] and not peer.get('podSelector'):
                            broad = True  # All namespaces/all Pods; prohibited by this example's baseline.
            add('fail' if broad else 'review' if unknown else 'pass', resource, 'egress_targets',
                '未发现示例定义的全目标出站放行',
                '检查所有选中策略的并集；CIDR 组合、目标授权与端口范围需人工核对')
        add('review', resource, 'runtime_network', '验证实际网络执行与获准目的地',
            '包含 CNI、完整策略集合、DNS、出口代理、直连绕过及元数据路径')
        add('review', resource, 'runtime_identity', '验证实际 RBAC 与凭证生命周期',
            '包含身份联邦、挂载文件权限、读取范围、更新及撤销效果')
        add('review', resource, 'artifact_trust', '验证制品来源、签名策略与已知漏洞',
            '摘要形式或占位清单不能提供这些证据')
    return rows


def result_code(rows):
    return 1 if any(r.status == 'fail' for r in rows) else 3 if any(r.status == 'review' for r in rows) else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest')
    parser.add_argument('--namespace', default='default', help='未写 namespace 时的默认值')
    parser.add_argument('--json', action='store_true', help='输出结构化检查结果')
    args = parser.parse_args(argv)
    try:
        rows = check(load_documents(args.manifest), args.namespace)
    except (InputError, RecursionError):
        # No parser exception, input line, credential value, or full manifest in output.
        print('输入错误：清单结构、格式或依赖不满足示例要求；请参阅 README。', file=sys.stderr)
        return 2
    counts = {s: sum(r.status == s for r in rows) for s in ('pass', 'fail', 'review')}
    if args.json:
        print(json.dumps({'scope': 'static-manifest-subset', 'counts': counts,
                          'findings': [asdict(r) for r in rows]}, ensure_ascii=False, indent=2))
    else:
        marks = {'pass': '✓', 'fail': '✗', 'review': '?'}
        for row in rows:
            print(f'{marks[row.status]} {row.resource}: {row.item}' + (f' —— {row.detail}' if row.detail else ''))
        print(f"\n通过 {counts['pass']} / 不通过 {counts['fail']} / 待验证 {counts['review']}")
        print('静态检查结果，不是部署安全认证。')
    return result_code(rows)


if __name__ == '__main__':
    sys.exit(main())
