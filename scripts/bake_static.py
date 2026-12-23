#!/usr/bin/env python3
"""把脚本渲染的内容写成静态正文，让不运行 JavaScript 的搜索引擎和 AI 也能读到。

页面各标签页的内容都在脚本里，直接抓取只能得到空壳。本脚本用 Chrome 打开页面，
逐个点开标签页，把文字整理成 <section id="static-text"> 写回 index.html。
有脚本时这一段是隐藏的（内容与各标签页相同），没有脚本时直接显示。

改了页面内容后重新运行：python3 scripts/bake_static.py
需要：pip install playwright，以及本机 Chrome
"""
import functools, html, http.server, re, sys, threading
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent
# 每站：标题；要点开的标签页（按底部导航的序号，每天随机的首页不收）；额外的点击；不写入的元素；
# history：首页按日期只显示一段的编年数据，直接从源码的 HISTORY 取全部
SITES = {
    'yisheng': dict(h1='苏东坡：浮沉一生', tabs=[1, 2, 3], timeline='浮沉编年'),
    'libai': dict(h1='李白', tabs=[1, 2, 3], drop='.poem-sign'),
    'dufu': dict(h1='杜甫', tabs=[1, 2, 3], history='生平九卷'),
    'kongzi': dict(h1='孔子', tabs=[1, 2, 3]),
    'caocao': dict(h1='曹操', tabs=[0, 1, 2, 3], also={0: ['.face-btn.villain']}),
    'songhuizong': dict(h1='宋徽宗赵佶', tabs=[1, 2, 3, 4], history='编年：艺事与国事'),
    'maozedong': dict(h1='毛泽东', tabs=[0, 1, 2, 3], drop='.poem-content,.pc-content,.modal-content,.poem-text'),
    'maoxuan': dict(h1='毛选：语录、诗词、哲思', tabs=[1, 2, 4], drop='.poem-content'),
}
READ = r'''([root, drop]) => {
    const live = document.querySelector(root), hidden = [...live.querySelectorAll('*')].map(e => getComputedStyle(e).display === 'none');
    const main = live.cloneNode(true);
    [...main.querySelectorAll('*')].filter((e, i) => hidden[i]).forEach(e => e.remove());
    // 并排的小标签（“701”“0 岁”）之间没有文字，补一个逗号隔开
    main.querySelectorAll('span + span, span + div, div + span').forEach(e => { if (e.previousSibling === e.previousElementSibling && e.textContent.trim().length > 1 && e.previousElementSibling.textContent.trim().length > 1 && !/^《/.test(e.textContent.trim())) e.prepend('，'); });
    main.querySelectorAll('button, svg, input, .modal, .face-toggle, .related, ' + (drop || '.none')).forEach(e => e.remove());
    const out = [], block = e => [...e.children].some(c => !['BR', 'SPAN', 'STRONG', 'EM', 'B', 'I', 'A', 'SMALL', 'RUBY'].includes(c.tagName));
    const walk = e => {
        for (const c of e.childNodes) {
            if (c.nodeType === 3) { if (c.textContent.trim()) out.push(['p', c.textContent]); continue; }
            if (c.nodeType !== 1) continue;
            if (block(c)) { walk(c); continue; }
            c.querySelectorAll('br').forEach(b => b.replaceWith('\n'));
            const t = c.textContent.trim(), k = c.className + '';
            if (!t) continue;
            out.push([/label$|div-label|divider/.test(k) && !/ach-label|layer-label/.test(k) ? 'h2' : /title|name|who$|disc-name/.test(k) || /^H[1-4]$/.test(c.tagName) ? 'h3' : 'p', t]);
        }
    };
    walk(main);
    return out;
}'''
CJK = r'\u3400-\u9fff，。、；：？！「」《》·—'

def tidy(t):
    # 版面用的字间空格（“杀 吕 伯 奢”）还原成正常词语
    t = re.sub(rf'(?<=[{CJK}])[ \t\u3000]+(?=[{CJK}])', '', t).replace('，，', '，')
    t = re.sub(r'^，|\s*展阅全篇 ›\s*', '', t)
    t = re.sub(r'(?<=.)(?<!，)小夫子 ?(?=\d)', '，小夫子 ', t)
    return re.sub(r'\n{2,}', '\n', re.sub(r'[ \t\u3000]+', ' ', t)).strip()

def render(items):
    seen, out, num = set(), [], ''
    for tag, t in items:
        t = tidy(t)
        if t == '—太白': continue
        if re.fullmatch(r'\d{1,2}', t): num = t; continue
        if t.startswith('岁') and num: t = f'{num} 岁{t[1:]}'
        num = ''
        if not re.search(r'[\u3400-\u9fffA-Za-z]', t) and not re.search(r'\d{3}', t): continue
        if len(t) < 2: continue
        if tag != 'h2' and len(t) > 12 and t in seen: continue
        seen.add(t)
        out.append(f'<{tag}>' + '<br>'.join(html.escape(x.strip(), quote=False) for x in t.split('\n')) + f'</{tag}>')
    return '\n'.join(out)

def write(page_html, body):
    block = f'<!--static-->\n{body}\n<!--/static-->'
    if '<!--static-->' not in page_html: raise SystemExit('index.html 缺少 <!--static--> 标记')
    return re.sub(r'<!--static-->.*?<!--/static-->', lambda _: block, page_html, flags=re.S)

def main():
    # 除首页外的子页面
    return ''.join(bake(f) for f in ('index.html', 'yisheng.html', 'nianpu.html') if (ROOT / f).exists())

def bake(file):
    index = ROOT / file
    src = index.read_text()
    host = re.search(r'canonical" href="https://([\w-]+)\.', src)[1]
    if file != 'index.html': host = index.stem
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a): pass
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=str(ROOT)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    items = []
    with sync_playwright() as p:
        b = p.chromium.launch(channel='chrome')
        pg = b.new_page(viewport={'width': 480, 'height': 900}, locale='zh-CN')
        hook(pg)
        pg.goto(f'http://127.0.0.1:{srv.server_port}/{file}')
        pg.wait_for_timeout(1500)
        if host == 'dongpo-pyq':
            title = '苏东坡的朋友圈'
            data, tags = pg.evaluate("async () => { const m = await import('/graph-data.js'); return [m.DATA.nodes || m.DATA, m.TAGS]; }")
            for ring, name in ((1, '长辈：师尊前辈'), (2, '同辈：知己同道'), (3, '晚辈：门生后学')):
                items.append(('h2', name))
                for n in data:
                    if n['ring'] == ring:
                        items.append(('h3', n['name'].replace(' ', '') + (f"（{n['alt']}）" if n.get('alt') else '')))
                        items.append(('p', '、'.join(tags.get(t, t) for t in n.get('tags', [])) + '。' + n['note'] if n.get('tags') else n['note']))
        elif host == 'nianpu':
            title = '东坡先生年谱'
            pg.click('#btnExpand')
            items += pg.evaluate(READ, ['.main', '.yr-cue,.ops-row,.facet-bar,.yr-tags'])
        elif pg.locator('.t-node').count():
            title = '解压苏东坡：苏轼一生的八个时期'
            for i in range(pg.locator('.t-node').count()):
                items.append(('h2', pg.evaluate('i => `${P[i].place}（${P[i].years}，${P[i].age}）`', i)))
                pg.evaluate('i => go(i)', i)
                items += [('h3' if t == 'h2' else t, x) for t, x in pg.evaluate(READ, ['#slice', None])]
        else:
            cfg = SITES[host]
            title = cfg['h1']
            if cfg.get('history'):
                items.append(('h2', cfg['history']))
                for h in pg.evaluate('(' + re.search(r'var HISTORY = (\[.*?\n  \]);', src, re.S)[1] + ')'):
                    items.append(('h3', f"{h['year']} 年，{h['age']} 岁，{h['city']}" + (f"（{h['era'].replace(' ', '')}）" if h.get('era') else '')))
                    items += [('p', h['event'])] if h.get('event') else [('p', '艺事：' + h['art']), ('p', '国事：' + h['state'])]
            if cfg.get('timeline'):
                items.append(('h2', cfg['timeline']))
                for h in pg.evaluate('TIMELINE'):
                    items += [('h3', f"{h['year']} 年，{h['age']} 岁，{h['place']}：{h['title'].replace(' ', '')}"), ('p', h['event'] + h['work'])]
            for i in cfg['tabs']:
                btn = pg.locator('.nav button').nth(i)
                btn.click(); pg.wait_for_timeout(250)
                items += pg.evaluate(READ, ['main', cfg.get('drop')])
                for sel in cfg.get('also', {}).get(i, []):
                    pg.locator(sel).click(); pg.wait_for_timeout(250)
                    items += pg.evaluate(READ, ['main', cfg.get('drop')])
        b.close()
    body = f'<section id="static-text" aria-label="{title}">\n' + render(items) + '\n</section>'
    if '<h1' not in re.sub(r'<!--static-->.*?<!--/static-->', '', src, flags=re.S): body = f'<h1 class="sr-only">{title}</h1>\n' + body
    index.write_text(write(src, body))
    print(file, '静态正文', len(re.sub(r'<[^>]+>|\s', '', body)), '字')
    return body

def hook(page): pass

if __name__ == '__main__':
    main()
