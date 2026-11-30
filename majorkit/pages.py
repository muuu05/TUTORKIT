"""사이트 화면 (2026-11-30 선생님: 서버 디자인이 별로 — 신경 써서). 모양은 static/site.css.

홈의 주인공은 강의마다 그리는 '타임라인 띠': 챕터 길이 비율 · 문제 자리 · 푼 문제(맞음 · 틀림)를 그대로 보여 준다.
"""

BASE = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{% block title %}MajorKit{% endblock %}</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600&family=IBM+Plex+Sans+KR:wght@400;500;600;700&display=swap">
<link rel="stylesheet" href="/static/site.css?v={{ v }}"></head><body>
{% if session.get('in') %}<header class="top"><a class="mark" href="/">MajorKit</a>
<span class="budget" title="이번 달 AI 대본 작성 비용">AI ${{ '%.2f'|format(spent) }} / ${{ '%g'|format(cap) }}<i><b style="width:{{ [100, 100 * spent / cap if cap else 0]|min }}%"></b></i></span>
<a class="out" href="/logout">나가기</a></header>{% endif %}
<main>{% block body %}{% endblock %}</main>{% block dock %}{% endblock %}</body></html>"""

LOGIN = """{% extends base %}{% block body %}<form class="gate" method="post">
<span class="mark">MajorKit</span><p>강의 슬라이드를 올리면, 자세한 설명과 난이도별 문제가 있는 인강으로 바꿔 줘요.</p>
{% if err %}<div class="note bad" role="alert">{{ err }}</div>{% endif %}
<label for="key" class="soft">로그인 키</label><input id="key" type="password" name="key" autocomplete="current-password" autofocus>
<button class="btn go">들어가기</button>
<p class="soft">키를 잊었으면 서버 콘솔에서 <code>python -m majorkit key</code>로 새로 만들어요.</p></form>{% endblock %}"""

HOME = """{% extends base %}{% block body %}
{% if msg %}<div class="note bad" role="alert">{{ msg }}</div>{% endif %}
<section><h1>내 강의</h1>
{% for c in cards %}<article class="lec"><div class="head"><a class="title" href="{{ c.href }}">{{ c.title }}</a>
<span class="state {{ 'live' if c.live }}">{{ c.state }}</span><span class="meta">{{ c.meta }}</span></div>
{% if c.strip %}<div class="strip" aria-hidden="true">{% for w, done in c.strip %}<span class="{{ 'done' if done }}" style="flex:{{ w }}"></span>{% endfor %}{% for x, cls in c.dots %}<i class="{{ cls }}" style="left:{{ x }}%"></i>{% endfor %}</div>
{% else %}<div class="strip wait" aria-hidden="true"><span style="flex:1"></span></div>{% endif %}
<div class="foot"><span>{{ c.line }}</span>{% if c.action %}<a class="btn {{ 'go' if c.primary }}" href="{{ c.href }}">{{ c.action }}</a>{% endif %}</div></article>
{% endfor %}</section>
<section><h2>새 강의 만들기</h2>
<form class="drop" id="drop" method="post" action="/upload" enctype="multipart/form-data"><input type="hidden" name="csrf" value="{{ csrf }}">
<p>강의 슬라이드 PDF를 고르거나 여기에 끌어다 놓으세요. {{ max_pages }}쪽, 40MB까지 올릴 수 있어요.</p>
<div class="pick"><input type="file" name="pdf" id="pdf" accept="application/pdf" required>
<label class="soft" for="model">대본을 쓸 AI</label><select name="model" id="model">{% for k, v in models.items() %}<option value="{{ k }}" {{ 'selected' if k == default }}>{{ v[0] }}</option>{% endfor %}</select>
<button class="btn go">올리고 대본 쓰기</button></div>
{% if not ai_ready %}<div class="note bad">Claude API 키가 서버에 없어서 대본을 쓸 수 없어요. 노트북에서 <code>fly secrets set ANTHROPIC_API_KEY=… -a majorkit-bm</code>을 실행해 주세요.</div>{% endif %}
{% if not tts_ready %}<div class="note bad">ElevenLabs 키가 서버에 없어서 목소리를 받을 수 없어요. <code>fly secrets set ELEVENLABS_API_KEY=… -a majorkit-bm</code></div>{% endif %}
<p class="soft">대본이 나오면 먼저 읽고 고친 다음에 목소리를 받아요. 교수님 자료는 본인 공부용으로만 써 주세요.</p></form></section>
<script>(function(){var d=document.getElementById('drop'),f=document.getElementById('pdf');['dragenter','dragover'].forEach(function(e){d.addEventListener(e,function(v){v.preventDefault();d.classList.add('over')})});
['dragleave','drop'].forEach(function(e){d.addEventListener(e,function(v){v.preventDefault();d.classList.remove('over')})});d.addEventListener('drop',function(v){if(v.dataTransfer.files.length){f.files=v.dataTransfer.files}})})()</script>{% endblock %}"""

STATUS = """{% extends base %}{% block title %}{{ l.title }} — MajorKit{% endblock %}{% block body %}<section style="display:grid;gap:22px"><h1>{{ l.title }}</h1>
<ol class="steps">{% for s in steps %}<li class="{{ 'done' if loop.index0 < at else 'on' if loop.index0 == at }}">{{ s }}</li>{% endfor %}</ol>
{% if l.error %}<div class="note bad" role="alert">{{ l.error }}</div>{% endif %}
{% if l.status in ('writing','voicing') %}<div style="display:grid;gap:8px"><p><b>{{ names[l.status] }}</b> <span id="pg" class="soft">{{ l.progress or '차례를 기다리는 중' }}</span></p><div class="meter"><b id="pb" style="width:4%"></b></div></div>
<p class="soft">이 화면을 열어 두면 서버가 꺼지지 않아요. 닫았다가 다시 열어도 하던 곳부터 이어서 해요.</p>
<script>setInterval(function(){fetch('/l/{{ l.id }}/status.json').then(function(r){return r.json()}).then(function(d){if(d.status!=='{{ l.status }}'){location.reload();return}
document.getElementById('pg').textContent=d.progress||'차례를 기다리는 중';var m=/(\\d+)\\/(\\d+)/.exec(d.progress||'');if(m)document.getElementById('pb').style.width=Math.max(4,100*m[1]/m[2])+'%'}).catch(function(){})},3000)</script>
{% else %}<form method="post" action="/l/{{ l.id }}/start"><input type="hidden" name="csrf" value="{{ csrf }}"><button class="btn go">{{ '이어서 대본 쓰기' if l.parts else '대본 쓰기' }}</button></form>{% endif %}
<form method="post" action="/l/{{ l.id }}/delete" style="display:flex;gap:12px;align-items:center;flex-wrap:wrap"><input type="hidden" name="csrf" value="{{ csrf }}"><label class="soft"><input type="checkbox" name="sure" required> 이 강의를 지워요 (되돌릴 수 없어요)</label><button class="btn danger">강의 지우기</button></form></section>{% endblock %}"""

REVIEW = """{% extends base %}{% block title %}{{ l.title }} — MajorKit{% endblock %}{% block body %}
<section style="display:grid;gap:16px"><h1>{{ l.title }}</h1>
<ol class="steps">{% for s in steps %}<li class="{{ 'done' if loop.index0 < at else 'on' if loop.index0 == at }}">{{ s }}</li>{% endfor %}</ol>
{% if l.error %}<div class="note bad" role="alert">{{ l.error }}</div>{% endif %}{% if saved %}<div class="note ok" role="status">대본을 저장했어요.</div>{% endif %}
<p class="soft">목소리를 받기 전에 설명과 문제를 읽어 보세요. 틀린 곳을 먼저 고쳐야 목소리 크레딧을 아껴요. 보라색으로 표시된 줄(보충, 비유, 생각 넓히기)은 슬라이드에 없는 내용이에요.</p></section>
<form id="script" method="post" action="/l/{{ l.id }}/script" class="review"><input type="hidden" name="csrf" value="{{ csrf }}">
<nav class="toc" aria-label="챕터">{% for ch in script.chapters %}<a href="#c{{ loop.index0 }}">{{ ch.slides }}{{ '쪽 ' if ch.slides }}{{ ch.title }}</a>{% endfor %}<a href="#json">전체 JSON</a></nav>
<div>{% for ch in script.chapters %}{% set ci = loop.index0 %}<section class="chapter" id="c{{ ci }}"><h2>{{ ch.title }}{% if ch.slides %}<small>{{ ch.slides }}쪽</small>{% endif %}</h2>
{% for b in ch.beats %}{% set bi = loop.index0 %}{% if b.quiz %}<div class="prob"><span class="lv l0">영상 속</span><div>{{ b.quiz.q }}<div class="ans">정답 {{ 'ABCD'[b.quiz.a] }}. {{ b.quiz.o[b.quiz.a] }}</div></div></div>
{% else %}<div class="beat"><span class="kind {{ 'extra' if b.scene.badge }}">{{ b.scene.badge or ('칸' if b.scene.type == 'grid' else '목록') }}</span><div><textarea name="say.{{ ci }}.{{ bi }}" rows="2" aria-label="자막">{{ b.say }}</textarea><div class="scene">화면: {{ b.scene.title }}</div></div></div>{% endif %}{% endfor %}
{% for p in ch.problems or [] %}<div class="prob"><span class="lv l{{ p.lv }}">{{ ['','기본','응용','심화','공책'][p.lv] }}</span><div>{{ p.q }}{% if p.o %}<div class="ans">정답 {{ 'ABCD'[p.a] }}. {{ p.o[p.a] }}</div>{% else %}<div class="ans">풀이: {{ p.sol[:140] }}{{ '…' if p.sol|length > 140 }}</div>{% endif %}</div></div>{% endfor %}</section>{% endfor %}
<details id="json"><summary>문제와 화면까지 고치기 (전체 JSON)</summary><p class="soft" style="margin:8px 0">여기에 JSON을 붙여 넣고 저장하면 위의 자막 칸 대신 이 내용으로 바뀌어요. 지금 내용은 <a href="/l/{{ l.id }}/script.json">script.json</a>에서 받을 수 있어요.</p>
<textarea class="json" name="json" placeholder="비워 두면 위에서 고친 자막만 저장해요" aria-label="전체 JSON"></textarea></details>
<p class="soft" style="margin-top:14px">자막을 고치면 읽을 글도 같은 글로 바뀌어요. 영어 용어의 발음을 따로 적으려면 JSON에서 tts를 고쳐요.</p></div></form>
<form id="del" method="post" action="/l/{{ l.id }}/delete" style="display:flex;gap:12px;align-items:center;flex-wrap:wrap"><input type="hidden" name="csrf" value="{{ csrf }}"><label class="soft"><input type="checkbox" name="sure" required> 이 강의를 지워요 (되돌릴 수 없어요)</label><button class="btn danger">강의 지우기</button></form>
<form id="make" method="post" action="/l/{{ l.id }}/make"><input type="hidden" name="csrf" value="{{ csrf }}"></form>{% endblock %}
{% block dock %}<div class="dock"><div class="in"><span class="sum">대본 {{ n.beats }}줄, 읽을 글 {{ '{:,}'.format(n.chars) }}자, 문제 {{ n.problems[1] + n.problems[2] + n.problems[3] + n.problems[4] }}개, AI ${{ '%.2f'|format(l.spent) }}</span>
<button class="btn quiet" form="script">대본 저장</button>{% if l.durs %}<a class="btn quiet" href="/l/{{ l.id }}/play">강의 보기</a>{% endif %}
<button class="btn go" form="make">{{ '목소리 다시 받기' if l.durs else '목소리 받기' }}</button></div></div>{% endblock %}"""
