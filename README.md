# 재즈·퓨전·펑크 기타리스트 소식 → 텔레그램 채널 알림기

재즈, 퓨전, 펑크, 스무스 재즈, 록/블루스 기타리스트들의 **공연, 투어, 내한, 앨범 발매, 라이브/인터뷰** 소식을 Google News RSS(무료, API 키 불필요)로 자동 수집하고 **텔레그램 채널**에 푸시하는 Python 프로그램입니다.

## 포함된 기본 아티스트 (`config/artists.json`)

기본 활성(`enabled: true`) 17팀:
- **Modern Jazz**: John Scofield, Pat Metheny, Wolfgang Muthspiel, Kevin Eubanks
- **Jazz Fusion**: John McLaughlin, Mike Stern, Scott Henderson, Wayne Krantz, Hiram Bullock, Frank Gambale
- **Funk / Soul-Jazz**: Cory Wong, Eric Krasno (`Soulive`)
- **Smooth / Acoustic Jazz**: Norman Brown, Paul Jackson Jr., Acoustic Alchemy (`Greg Carmichael`, `Miles Gilderdale`), **George Benson**, **Earl Klugh**

확장 목록(Kurt Rosenwinkel, Julian Lage, Allan Holdsworth, Robben Ford, Derek Trucks 등)도 같은 파일에 들어 있으며 `"enabled": true`로 바꾸면 바로 포함됩니다.

---

## 1. 설치 및 `.env` 설정

이미 필요한 라이브러리가 설치되어 있지 않다면:
```powershell
pip install -r requirements.txt
```

`.env.example`을 복사해 `.env` 파일을 만들고 아래 값을 입력하세요.
```powershell
Copy-Item .env.example .env
```

### 텔레그램 봇 & 채널 연결 방법
1. 텔레그램에서 **`@BotFather`** 검색 → `/newbot` 실행 → 발급된 **Bot Token**을 `TELEGRAM_BOT_TOKEN`에 입력.
2. 알림을 받을 **텔레그램 채널** 생성.
3. 채널 설정 → **관리자(Administrators)** → 방금 만든 봇을 추가(**메시지 게시 권한** 부여).
4. `TELEGRAM_CHAT_ID` 입력:
   - 공개 채널: `@채널아이디`
   - 비공개 채널: `-100...` 형태의 숫자 ID (채널에 글 하나 올린 뒤 봇에게 `getUpdates` 또는 `@userinfobot` 등으로 확인)

---

## 2. 실행 방법

### 연결 테스트
```powershell
python main.py --test-telegram
```

### 드라이런 (텔레그램 전송 없이 콘솔 미리보기)
```powershell
python main.py --dry-run
```
특정 아티스트만 테스트:
```powershell
python main.py --dry-run --artist "George Benson" --days 30
```

### 실제 수집 및 채널 푸시
```powershell
python main.py
```
또는 `run_news.bat` 실행.

### 유용한 옵션
| 옵션 | 설명 |
| --- | --- |
| `--dry-run` | 발송 및 DB 기록 없이 결과만 출력 |
| `--seed` | 첫 실행 시 기존 기사를 발송 없이 '이미 본 소식'으로 DB에 저장 |
| `--days 14` | 최근 14일 이내 소식 수집 |
| `--max 30` | 한 번 실행 시 최대 발송 기사 수 |
| `--artist "Pat Metheny"` | 특정 아티스트만 검색 |
| `--all` | `enabled: false`인 확장 기타리스트까지 모두 포함 |
| `--mode single` | 묶음(`digest`) 대신 기사별 개별 메시지로 발송 |
| `--no-ko` | 한국어(내한/공연/앨범) 뉴스 검색 생략 |

---

## 3. 자동 실행 (Windows 작업 스케줄러)

매일 오전 9시에 자동 실행하려면 **작업 스케줄러 → 기본 작업 만들기**:
- 트리거: 매일 `09:00`
- 프로그램/스크립트: `C:\Program Files\Python311\python.exe`
- 인수 추가: `main.py`
- 시작 위치: `c:\Users\kyung.kang\Documents\개인업무\파이선스터디\90. 재즈뮤지션 소식`

(중복 기사는 `data/seen_news.db` SQLite DB로 자동 차단됩니다.)

---

## 4. 단위 테스트 실행
```powershell
python -m unittest discover -s tests -v
```
