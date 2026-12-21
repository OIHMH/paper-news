# 데일리 논문 뉴스페이퍼

추적 저자들의 새 논문을 매일 아침 7시(KST)에 신문 형태의 웹페이지로 발행합니다.
데이터는 [OpenAlex](https://openalex.org)에서 가져옵니다.

## 지면 구성

| 섹션 | 내용 |
| --- | --- |
| 오늘의 헤드라인 | A 그룹 저자의 새 논문 전부 |
| 관심 저자 소식 | B·C 그룹 저자의 새 논문 중 키워드 2점 이상 |
| 한두 다리 건너 | 추적 저자의 단골 공저자(최근 3년 3편 이상 공저) 논문 중 핵심 키워드 포함 |
| 주제 레이더 | 저자와 무관하게 `radar_queries`로 검색된 새 논문 중 핵심 키워드 포함 |
| 오늘의 고전 | 추적 저자의 피인용 상위 논문 중 하나 (매일 바뀜) |
| 최근 30일 | 지난 30일 동안 실린 논문 목록 |

## 수정하는 법

- 저자 추가·삭제: `config/authors.yaml`
- 키워드·검색어: `config/keywords.yaml`

GitHub 웹에서 파일을 열고 연필 아이콘으로 고친 뒤 Commit 하면 다음 날부터 반영됩니다.
바로 보고 싶으면 Actions 탭 → Daily paper newspaper → Run workflow.

## 처음 설정 (한 번만)

1. Settings → Secrets and variables → Actions → New repository secret
   - Name: `OPENALEX_API_KEY`, Secret: OpenAlex 키
2. Settings → Pages → Build and deployment → Source: **GitHub Actions**
3. Actions 탭 → Daily paper newspaper → Run workflow
4. 몇 분 뒤 `https://<아이디>.github.io/paper-news/` 에서 확인

## 로컬 실행

```
pip install -r requirements.txt
OPENALEX_API_KEY=... python scripts/build.py
```
