# my-stock-team

한국주식 리서치를 위한 Claude Code 플러그인입니다. 종목명을 입력하면 5개 애널리스트 서브에이전트가 협업해 학습용 PPTX 리포트를 만듭니다.

## 구성

```
my-stock-team/
├─ .claude-plugin/
│  ├─ plugin.json        # 플러그인 매니페스트 (name: my-stock-team, version: 1.0.0)
│  └─ marketplace.json   # 설치 카탈로그
├─ agents/               # 서브에이전트 5종
│  ├─ fundamental-analyst.md   # 재무·공시 (DART)
│  ├─ market-chart-analyst.md  # 가격·추세 (FinanceDataReader)
│  ├─ news-sentiment-analyst.md# 뉴스·심리 (웹서치)
│  ├─ risk-manager-kr.md       # 리스크 종합 (pykrx)
│  └─ report-validator.md      # 완성 리포트 품질 점검(통과/보류)
├─ skills/
│  └─ report-pptx/       # reports/{종목}.md → 디자인 PPTX
│     ├─ SKILL.md
│     └─ build_pptx.py
└─ commands/
   └─ stock-report.md    # 실행 흐름 커맨드: /my-stock-team:stock-report <종목명>
```

## 설치

```
/plugin marketplace add <이 폴더 또는 저장소 경로>
/plugin install my-stock-team@my-stock-team
```

설치 후:
- 커맨드: `/my-stock-team:stock-report 삼성전자`
- 스킬: `/report-pptx 삼성전자` (또는 커맨드가 자동 호출)
- 에이전트는 작업 성격에 따라 자동 위임되거나 이름으로 호출됩니다.

## 사전 준비 (사용자 환경)

이 플러그인에는 **비밀값이 포함되어 있지 않습니다.** 각자 환경에서 준비하십시오.

1. **DART API 키**: 프로젝트 루트 `.env`에 본인 키를 넣습니다.
   ```
   DART_API_KEY=발급받은_키
   ```
   (키는 https://opendart.fss.or.kr 에서 무료 발급)
2. **파이썬 패키지**:
   ```
   pip install --user opendartreader "pandas<3" finance-datareader pykrx python-pptx matplotlib
   ```
   - `opendartreader`는 import 이름이 소문자입니다: `import opendartreader`
   - `pandas<3` 핀에 유의하십시오(pykrx 요구).
   - PPTX 한글 차트 폰트로 Malgun Gothic(맑은 고딕)을 사용합니다(Windows 기본 탑재).

## 실행 흐름 (커맨드가 수행)

1. fundamental-analyst (가장 먼저)
2. market-chart-analyst + news-sentiment-analyst (병렬)
3. risk-manager-kr (종합, 마지막)
4. `reports/{종목}.md` 5부 구성으로 조립
5. report-validator 품질 점검 → 통과 시 진행
6. report-pptx 스킬로 `reports/{종목}.pptx` 생성

## 가드레일 (학습용)

- 모든 수치에 `(출처: 데이터명, 연도/날짜)` 표기, 출처 없는 수치 금지.
- 데이터 미확보 → "확인 불가", 출처 없는 뉴스·루머 → "미확인".
- 매수·매도·보유·목표가·비중 확대/축소 등 투자 행동 단정 금지(판단 근거까지만).
- 리포트 첫머리 "무료 공개 데이터 기반 학습용" 한 줄 + 끝에 출처·기준일 목록.

본 플러그인 산출물은 학습용 분석이며 투자 권유가 아닙니다.
