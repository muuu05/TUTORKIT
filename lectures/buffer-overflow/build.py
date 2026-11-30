import json, re, sys
D, P = sys.argv[1], sys.argv[2]
src = open(D + '/page.html', encoding='utf-8').read()
style = re.search(r'<style>(.*?)</style>', src, re.S).group(1)
body = re.search(r'</head><body>(.*?)<script src="(?:beats|old).js">', src, re.S).group(1)
js = re.search(r'<script src="(?:beats|new).js"></script>\s*<script>(.*?)</script>', src, re.S).group(1)
beats = open(D + '/beats.js', encoding='utf-8').read().split("if (typeof module")[0]
durs = open(D + '/dur.json').read()
style = style.replace('body{width:1280px;height:720px;overflow:hidden;', '#stage{position:absolute;left:0;top:0;transform-origin:0 0;width:1280px;height:720px;overflow:hidden;')
style = style.replace('"Noto Sans CJK KR"', '"Noto Sans KR"').replace("'Noto Sans CJK KR'", "'Noto Sans KR'").replace('"DejaVu Sans Mono"', '"IBM Plex Mono"')
style = re.sub(r'(^|\})\s*([^{}@]+)\{', lambda m: m.group(1) + '\n' + ','.join(('#stage ' + s.strip()) if not s.strip().startswith(('#stage', ':root', '*')) else s.strip() for s in m.group(2).split(',')) + '{', style)
style = style.replace('*{box-sizing:border-box;margin:0}', '#stage *,#stage{box-sizing:border-box;margin:0}')
body = body.replace("'Noto Sans CJK KR'", "'Noto Sans KR'")
js = js.replace("function center(el){const r=el.getBoundingClientRect();return [r.left+r.width/2,r.top+r.height/2]}",
  "function center(el){const r=el.getBoundingClientRect(),s=$('stage').getBoundingClientRect(),k=s.width/1280;return [(r.left+r.width/2-s.left)/k,(r.top+r.height/2-s.top)/k]}")
js = js.replace("— 영상을 멈추고 풀어 봐도 좋아요", "")
shell = open(P + '/shell.html', encoding='utf-8').read()
out = shell.replace('/*STAGE_CSS*/', style).replace('<!--STAGE-->', body).replace('/*BEATS*/', beats).replace('/*ENGINE*/', js).replace('/*DURS*/', durs)
open(P + '/index.html', 'w', encoding='utf-8').write(out)
print(len(out))
