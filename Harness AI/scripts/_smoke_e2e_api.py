import sys, tempfile, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import run_worker as rw

rw.load_env(rw.HARNESS_ROOT / '.env')

captured = []

def fake_post(self, entry, key, payload):
    captured.append(payload['messages'])
    return True, {"choices": [{"message": {"content": "FAKE-OK"}}], "usage": {"total_tokens": 1}, "model": entry.model}

rw.HttpApiAdapter._post = fake_post

with tempfile.TemporaryDirectory() as d:
    root = pathlib.Path(d)
    h = root / 'docs' / 'harness'
    h.mkdir(parents=True)
    (h / 'SPEC.md').write_text('SPEC ' * 3000, encoding='utf-8')  # 15000 字 -> SPEC 应续传
    skills = h / 'skills'
    skills.mkdir()
    (skills / '长技能.md').write_text('B' * 20000, encoding='utf-8')  # 技能应续传
    (h / 'TASKS.md').write_text(
        '- [ ] T01 测试续传\n  交付物：out/result.md\n  技能：长技能\n', encoding='utf-8')

    paths = rw.Paths(root)
    task_block = rw.find_task_block((h / 'TASKS.md').read_text(encoding='utf-8'), 'T01')
    spec_text = (h / 'SPEC.md').read_text(encoding='utf-8')
    ok, summary = rw.HttpApiAdapter().run('T01', task_block, spec_text, paths)
    assert ok, summary
    assert (root / 'out' / 'result.md').read_text(encoding='utf-8') == 'FAKE-OK\n'

    msgs = captured[0]
    users = [m['content'] for m in msgs if m['role'] == 'user']
    assert len(users) >= 4, f"应有基础消息+SPEC续传+技能续传，实际 {len(users)} 条"
    full = '\n'.join(users)
    assert full.count('B') == 20000, f"技能内容丢失：{full.count('B')}"
    assert full.count('SPEC') >= 3000, f"SPEC 内容丢失：{full.count('SPEC')}"
    assert any(c.startswith('【续传 2/') for c in users[1:]), '缺续传标头'
print('E2E OK：API 通道多轮续传完整送达')
