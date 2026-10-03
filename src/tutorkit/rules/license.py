"""P3xx — 출처와 배포 범위.

기출·교과서 지문(restricted)은 본인 수업용으로만 가공한다.
판매·공유용 빌드(--profile distribute)에는 자작(original)·이용 허락(licensed) 지문만 들어간다.
"""

from __future__ import annotations

from . import Finding, Scope, Severity, rule


@rule("P301", "지문의 출처 이용 범위(license)를 알 수 있음", severity=Severity.WARN, scope=Scope.PASSAGE,
      principle="서비스 확장 시 어떤 지문을 배포할 수 있는지 데이터만으로 가려낼 수 있어야 한다")
def license_known(L, ctx):
    if L.passage.effective_license is None:
        yield Finding("license를 추정할 수 없음",
                      hint='"license": "restricted"(기출·교과서) | "original"(자작) | "licensed"(이용 허락)')


@rule("P302", "배포용 빌드에는 자작·이용 허락 지문만", severity=Severity.ERROR, scope=Scope.PASSAGE,
      principle="기출 원문이 담긴 결과물은 외부에 판매·배포하지 않는다 (v1 저작권 메모)")
def distributable(L, ctx):
    if ctx.profile != "distribute":
        return
    lic = L.passage.effective_license
    if lic not in ("original", "licensed"):
        yield Finding(f"license={lic or '미상'} — 배포용 빌드에 넣을 수 없음",
                      hint="자작 지문으로 바꾸거나, 이용 허락을 받은 뒤 license를 licensed로")
