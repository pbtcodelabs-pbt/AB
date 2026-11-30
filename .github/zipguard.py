#!/usr/bin/env python3
# 🛡️ زپ کا چوکیدار (PBT، 30 نومبر 2026 — مالک کا حکم)
# زپ کھلنے کے بعد، کمٹ سے پہلے چلتا ہے:
#  1) ہر بدلی ہوئی فائل کے لیے دیکھتا ہے کہ زپ کس پرانے ورژن سے بنی تھی (تاریخ میں سب سے ملتی جلتی نقل)؛
#     اگر اس کے بعد main میں نیا کام آ چکا ہو تو وہ کام مٹنے نہیں دیتا — تینوں کو جوڑتا ہے (git merge-file)،
#     ٹکراؤ ہو تو زپ والی بات مانی جاتی ہے، باقی main کا نیا کام بچ جاتا ہے۔
#  2) جانچ: HTML کے اندر کے اسکرپٹ اور .js فائلیں node سے (غلطی تو نہیں)، sw.js / index.html خالی یا آدھی تو نہیں۔
#     جانچ میں ناکامی پر زپ کی کوئی فائل نہیں لگتی (سب واپس HEAD)، اور ❌ کے ساتھ وجہ لکھی جاتی ہے۔
# استعمال: python3 .github/zipguard.py   (ریپو کی جڑ سے؛ checkout میں fetch-depth: 0 ہو)
import os, re, subprocess, sys, tempfile

MAX_BASES = 40
TEXT_EXT = ('.html', '.htm', '.js', '.mjs', '.css', '.json', '.md', '.txt', '.webmanifest', '.svg', '.xml', '.py', '.yml')
SKIP_TYPES = re.compile(r'^(application/(ld\+)?json|importmap|text/(template|x-template|html|plain|markdown|x-[a-z-]*template.*)|speculationrules)$', re.I)


def git(*a, check=True, text=True):
    r = subprocess.run(['git', *a], capture_output=True, text=text)
    if check and r.returncode:
        raise RuntimeError('git ' + ' '.join(a) + ': ' + (r.stderr if text else r.stderr.decode('utf-8', 'replace')))
    return r.stdout


def changed_files():
    out = git('status', '--porcelain', '-uall', '-z')
    files, items, i = [], out.split('\0'), 0
    while i < len(items):
        it = items[i]
        if not it:
            i += 1; continue
        st, path = it[:2], it[3:]
        if st[0] == 'R':
            i += 1
        if not path.lower().endswith('.zip') and not path.startswith('.github/'):
            files.append((st, path))
        i += 1
    return files


def head_blob(path):
    r = subprocess.run(['git', 'show', 'HEAD:' + path], capture_output=True)
    return r.stdout if r.returncode == 0 else None


def diff_size(a_path, b_path):
    r = subprocess.run(['git', 'diff', '--no-index', '--numstat', '--', a_path, b_path], capture_output=True, text=True)
    tot = 0
    for ln in r.stdout.splitlines():
        p = ln.split('\t')
        if len(p) >= 2 and p[0].isdigit() and p[1].isdigit():
            tot += int(p[0]) + int(p[1])
    return tot


def merge_file(path, tmp):
    """زپ کی فائل (ورکنگ ٹری) + main (HEAD) + زپ کی بنیاد (تاریخ میں سب سے قریب) → جوڑ"""
    head = head_blob(path)
    if head is None:
        return None  # نئی فائل
    new = open(path, 'rb').read()
    if new == head:
        return None
    try:
        new.decode('utf-8'); head.decode('utf-8')
    except UnicodeDecodeError:
        return None  # بائنری — ویسی
    shas = git('log', '--format=%H', '-n', str(MAX_BASES), 'HEAD', '--', path).split()
    if not shas:
        return None
    newp = os.path.join(tmp, 'new'); open(newp, 'wb').write(new)
    best, best_sha, best_p = None, None, None
    for k, sha in enumerate(shas):
        r = subprocess.run(['git', 'show', f'{sha}:{path}'], capture_output=True)
        if r.returncode:
            continue
        bp = os.path.join(tmp, f'b{k}'); open(bp, 'wb').write(r.stdout)
        d = diff_size(bp, newp)
        if best is None or d < best:
            best, best_sha, best_p = d, sha, bp
    if best_sha is None or best_sha == shas[0]:
        return None  # زپ تازہ ترین main سے بنی — کچھ جوڑنے کی ضرورت نہیں
    later = git('log', '--format=%h %s', f'{best_sha}..HEAD', '--', path).strip().splitlines()
    headp = os.path.join(tmp, 'head'); open(headp, 'wb').write(head)
    r = subprocess.run(['git', 'merge-file', '-p', '--theirs', '-L', 'main', '-L', 'base', '-L', 'zip', headp, best_p, newp], capture_output=True)
    if r.returncode < 0 or not r.stdout:
        return None
    merged = r.stdout
    if merged == new:
        return None
    open(path, 'wb').write(merged)
    return {'file': path, 'base': best_sha[:7], 'kept': later}


def js_ok(code, name, tmp, module=False):
    p = os.path.join(tmp, 'chk.mjs' if module else 'chk.js')
    open(p, 'w', encoding='utf-8').write(code)
    r = subprocess.run(['node', '--check', p], capture_output=True, text=True)
    if r.returncode == 0:
        return None
    msg = (r.stderr or '').strip().splitlines()
    msg = [m for m in msg if m.strip() and 'chk.' not in m[:6]][:3]
    return f'{name}: ' + ' | '.join(msg)[:300]


SCRIPT_RX = re.compile(r'<script\b([^>]*)>(.*?)</script\s*>', re.S | re.I)


def check_html(path, tmp):
    errs = []
    s = open(path, encoding='utf-8', errors='replace').read()
    for n, m in enumerate(SCRIPT_RX.finditer(s), 1):
        attrs, body = m.group(1), m.group(2)
        if re.search(r'\bsrc\s*=', attrs, re.I) or not body.strip():
            continue
        t = re.search(r'\btype\s*=\s*["\']?([^"\'\s>]+)', attrs, re.I)
        t = t.group(1) if t else ''
        if t and SKIP_TYPES.match(t):
            continue
        is_mod = t.lower() == 'module'
        if t and not is_mod and not re.match(r'^(text/(javascript|fm-boot)|application/javascript)$', t, re.I):
            # کوئی اور اپنی قسم (مثلاً text/fm-boot جیسا) — JS سمجھ کر جانچیں، مگر غلطی صرف تنبیہ
            e = js_ok(body, f'{path} اسکرپٹ #{n} ({t})', tmp)
            if e:
                print('::warning::' + e)
            continue
        line = s.count('\n', 0, m.start()) + 1
        e = js_ok(body, f'{path} لائن {line} کا اسکرپٹ', tmp, module=is_mod)
        if e:
            errs.append(e)
    return errs


def run_checks(files, tmp):
    errs = []
    for st, path in files:
        if not os.path.isfile(path):
            continue
        low = path.lower()
        head = head_blob(path)
        size = os.path.getsize(path)
        if head is not None and len(head) > 2000 and size < len(head) * 0.5 and (low.endswith('.html') or low.endswith('.js')):
            errs.append(f'{path}: فائل آدھی سے بھی کم رہ گئی ({len(head)} → {size} بائٹ) — شاید خالی / کٹی ہوئی')
        if os.path.basename(low) == 'sw.js' and size < 200:
            errs.append(f'{path}: sw.js خالی یا بہت چھوٹی ({size} بائٹ)')
        if low.endswith('.html') or low.endswith('.htm'):
            errs += check_html(path, tmp)
        elif low.endswith('.js') or low.endswith('.mjs'):
            try:
                code = open(path, encoding='utf-8').read()
            except UnicodeDecodeError:
                continue
            e = js_ok(code, path, tmp, module=low.endswith('.mjs'))
            if e:
                # کچھ .js فائلیں ES module ہوتی ہیں (import / export) — ان کو module کے طور پر بھی دیکھیں
                if re.search(r'^\s*(import|export)\b', code, re.M) and not js_ok(code, path, tmp, module=True):
                    e = None
            if e:
                errs.append(e)
    return errs


def summary(text):
    f = os.environ.get('GITHUB_STEP_SUMMARY')
    if f:
        open(f, 'a', encoding='utf-8').write(text + '\n')


def main():
    files = changed_files()
    if not files:
        print('🛡️ زپ کا چوکیدار: کوئی بدلی فائل نہیں'); return 0
    with tempfile.TemporaryDirectory() as tmp:
        merged = []
        for st, path in files:
            if os.path.isfile(path):
                try:
                    r = merge_file(path, tmp)
                except Exception as e:
                    print(f'::warning::{path}: جوڑ نہیں ہو سکا ({e}) — زپ والی فائل ویسی')
                    r = None
                if r:
                    merged.append(r)
        for m in merged:
            msg = f"🛡️ {m['file']}: زپ پرانے ورژن ({m['base']}) سے بنی تھی — main کا بعد والا کام بچا لیا: " + '؛ '.join(m['kept'][:8])
            print('::notice::' + msg); summary('- ' + msg)
        errs = run_checks(files, tmp)
    if errs:
        for e in errs:
            print('::error::❌ ' + e); summary('- ❌ ' + e)
        # کچھ نہ لگے: سب فائلیں واپس main جیسی (زپ خود ورک فلو ہٹاتا ہے)
        tracked = [p for st, p in files if head_blob(p) is not None]
        new_files = [p for st, p in files if head_blob(p) is None]
        if tracked:
            git('checkout', 'HEAD', '--', *tracked)
        for p in new_files:
            git('rm', '-q', '--cached', '--ignore-unmatch', '--', p, check=False)
            try:
                os.remove(p)
            except OSError:
                pass
        print('::error::❌ زپ کی جانچ ناکام — کوئی فائل نہیں بدلی گئی؛ درست زپ دوبارہ اپلوڈ کریں۔')
        return 1
    print(f'🛡️ زپ کا چوکیدار: {len(files)} فائلیں جانچی گئیں، سب ٹھیک' + (f'؛ {len(merged)} فائلوں میں main کا نیا کام بچایا' if merged else ''))
    return 0


if __name__ == '__main__':
    sys.exit(main())
