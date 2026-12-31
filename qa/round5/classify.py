"""Parallel interpretation of original amount probes. Raw lane stays unchanged."""
from pathlib import Path

p = Path("tests/test_model_fourth.py")
s = p.read_text()
assert s.count("return self.sent[n:]") == 1
s = s.replace("return self.sent[n:]", """messages = self.sent[n:]
        coverage = [m for m in messages if m[1] in ('coverage_pause','coverage_resume')]
        assert len(coverage) <= 1
        for uid, kind, body in coverage:
            assert uid == ALICE and "Daily warnings paused" in body and kind == 'coverage_pause'
            assert "Opening balance unverified" in body and "$" not in body and "STOP TRADING" not in body
        self.coverage = coverage
        return [m for m in messages if m not in coverage]""")
s = s.replace("seen[name] = len(got)", "assert not got and len(post.coverage) == 1\n            seen[name] = len(post.coverage)")
p.write_text(s)
p = Path("tests/test_model_fifth.py")
s = p.read_text()
assert s.count("else sent\n") == 1
p.write_text(s.replace("else sent\n","else (not sent and len(post.coverage) == 1)\n"))
