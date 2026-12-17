import sys, tempfile, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import run_worker as rw

long_text = ''.join(f'第{i}行\n' for i in range(3000))
pieces = rw.shard(long_text, 8000, '测试长文')
assert len(pieces) == 3, len(pieces)
rest = ''.join(p.split('\n', 1)[1] if p.startswith('【续传') else p for p in pieces[1:])
assert (pieces[0] + rest).replace('\n', '') == long_text.replace('\n', ''), '内容有丢失'
assert pieces[1].startswith('【续传 2/3'), pieces[1][:20]

assert rw.shard('abc', 8000, 'x') == ['abc']
assert rw.shard('', 8000, 'x') == []

with tempfile.TemporaryDirectory() as d:
    root = pathlib.Path(d)
    skills = root / 'docs' / 'harness' / 'skills'
    skills.mkdir(parents=True)
    (skills / '长技能.md').write_text('A' * 20000, encoding='utf-8')
    paths = rw.Paths(root)
    chunks = rw.build_handoff_extras('- [ ] T01 小任务\n技能：长技能', paths, '')
    assert isinstance(chunks, list) and len(chunks) == 3, chunks
    total_a = sum(c.count('A') for c in chunks)
    assert total_a == 20000, total_a
    assert any(c.startswith('【续传 2/3') for c in chunks)
print('SMOKE OK')
