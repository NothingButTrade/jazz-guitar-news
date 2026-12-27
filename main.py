"""CLI entrypoint for collecting guitarist news and pushing to Telegram."""

from __future__ import annotations

import argparse
import logging
import sys

from src.collector import collect_news
from src.config import DB_PATH, load_artists, load_settings
from src.gemini_filter import filter_and_translate_with_gemini
from src.itunes_collector import collect_itunes_albums
from src.notifier import TelegramNotifier, format_messages
from src.storage import NewsStore
from src.tour_collector import collect_tour_events


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="재즈·퓨전·펑크·록·블루스 기타리스트 소식 수집 및 텔레그램 전송기"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="텔레그램으로 보내지 않고 콘솔에 미리보기만 출력합니다.",
    )
    parser.add_argument(
        "--seed",
        action="store_true",
        help="현재 수집된 기사를 발송하지 않고 DB에 '이미 본 소식'으로만 기록합니다.",
    )
    parser.add_argument(
        "--test-telegram",
        action="store_true",
        help="텔레그램 채널 연결 확인용 테스트 메시지를 발송합니다.",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=None,
        help="최근 N일 이내 소식만 수집합니다 (기본값: .env의 DAYS_LOOKBACK).",
    )
    parser.add_argument(
        "--max",
        dest="max_items",
        type=int,
        default=None,
        help="한 번 실행 시 최대 발송 건수 (기본값: .env의 MAX_ITEMS_PER_RUN).",
    )
    parser.add_argument(
        "--artist",
        type=str,
        default=None,
        help="특정 아티스트 이름(또는 일부)으로만 수집합니다.",
    )
    parser.add_argument(
        "--all",
        dest="include_all",
        action="store_true",
        help="artists.json의 확장 목록(enabled: false)까지 모두 수집합니다.",
    )
    parser.add_argument(
        "--mode",
        choices=["digest", "single"],
        default=None,
        help="발송 형식 선택 (digest: 묶음 / single: 개별).",
    )
    parser.add_argument(
        "--album-days",
        type=int,
        default=None,
        help="iTunes 신보 검색 기간 (기본값: .env의 ALBUM_DAYS_LOOKBACK, 30일).",
    )
    parser.add_argument(
        "--no-tour",
        action="store_true",
        help="공식 홈페이지 투어 일정 크롤링을 건너뜁니다.",
    )
    parser.add_argument(
        "--no-itunes",
        action="store_true",
        help="iTunes Search API 신보 수집을 건너뜁니다.",
    )
    parser.add_argument(
        "--no-rss",
        action="store_true",
        help="Google News RSS 보조 수집을 건너뜁니다.",
    )
    parser.add_argument(
        "--no-gemini",
        action="store_true",
        help="Gemini 2.5 Flash 검증/번역 단계를 건너뜁니다.",
    )
    parser.add_argument(
        "--no-ko",
        action="store_true",
        help="한국어 뉴스 검색을 건너뜁니다.",
    )
    return parser


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="[%(asctime)s] %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    args = build_parser().parse_args()
    settings = load_settings()

    if args.test_telegram:
        notifier = TelegramNotifier(
            bot_token=settings.telegram_bot_token,
            chat_id=settings.telegram_chat_id,
            timeout=settings.request_timeout,
        )
        notifier.send_message(
            "🎸 <b>재즈 기타리스트 소식 봇</b> 연결 테스트에 성공했습니다!"
        )
        logging.info("테스트 메시지를 전송했습니다. (%s)", settings.telegram_chat_id)
        return 0

    days_lookback = args.days if args.days is not None else settings.days_lookback
    album_days = args.album_days if args.album_days is not None else settings.album_days_lookback
    max_items = args.max_items if args.max_items is not None else settings.max_items_per_run
    notify_mode = args.mode or settings.notify_mode
    enable_ko = False if args.no_ko else settings.enable_ko_news
    enable_tour = False if args.no_tour else settings.enable_tour_crawl
    enable_itunes = False if args.no_itunes else settings.enable_itunes_albums
    enable_rss = False if args.no_rss else settings.enable_google_rss
    enable_gemini = False if args.no_gemini else settings.enable_gemini

    artists = load_artists(include_all=args.include_all, artist_filter=args.artist)
    if not artists:
        logging.error("수집 대상 아티스트가 없습니다. config/artists.json 또는 --artist 옵션을 확인하세요.")
        return 1

    logging.info(
        "수집 시작: 아티스트 %d명 | 공식홈페이지=%s | iTunes신보=%s(%d일) | GoogleRSS=%s(%d일, KO=%s)",
        len(artists),
        "ON" if enable_tour else "OFF",
        "ON" if enable_itunes else "OFF",
        album_days,
        "ON" if enable_rss else "OFF",
        days_lookback,
        "ON" if enable_ko else "OFF",
    )

    deduped = {}
    if enable_tour:
        tour_items = collect_tour_events(
            artists=artists,
            request_timeout=settings.request_timeout,
            request_delay=max(0.5, settings.request_delay),
        )
        logging.info("[공식 홈페이지] 예정 공연 수집: %d건", len(tour_items))
        for item in tour_items:
            deduped[item.uid] = item

    if enable_itunes:
        album_items = collect_itunes_albums(
            artists=artists,
            days_lookback=album_days,
            request_timeout=settings.request_timeout,
            request_delay=1.0,
        )
        logging.info("[iTunes Search] 신보/발매 예정 수집: %d건", len(album_items))
        for item in album_items:
            deduped[item.uid] = item

    if enable_rss:
        rss_items = collect_news(
            artists=artists,
            days_lookback=days_lookback,
            enable_ko_news=enable_ko,
            request_timeout=settings.request_timeout,
            request_delay=settings.request_delay,
        )
        logging.info("[Google RSS] 엄격 필터 통과 소식: %d건", len(rss_items))
        for item in rss_items:
            deduped[item.uid] = item

    items = sorted(deduped.values(), key=lambda x: x.published_at, reverse=True)
    logging.info("전체 통합 소식(중복 제거 후): %d건", len(items))

    store = NewsStore(DB_PATH)
    unseen_items = store.filter_unseen(items)
    logging.info("미발송 신규 소식: %d건 (누적 저장: %d건)", len(unseen_items), store.count())

    if not unseen_items:
        logging.info("새로 보낼 소식이 없습니다.")
        return 0

    to_process = unseen_items[:max_items]

    if args.seed:
        saved = store.mark_seen(unseen_items)
        logging.info("시드 완료: %d건을 발송 없이 기록했습니다.", saved)
        return 0

    dropped_by_gemini = []
    if enable_gemini and settings.gemini_api_key:
        logging.info(
            "[Gemini] %s로 미발송 소식 %d건 검증/한국어 정리 중...",
            settings.gemini_model,
            len(to_process),
        )
        to_process, dropped_by_gemini = filter_and_translate_with_gemini(
            items=to_process,
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
        )
        logging.info(
            "[Gemini] 결과: 유지 %d건 | 제외 %d건",
            len(to_process),
            len(dropped_by_gemini),
        )
    elif enable_gemini:
        logging.info("[Gemini] GEMINI_API_KEY가 설정되지 않아 검증/번역을 건너뜁니다.")

    if args.dry_run:
        messages = format_messages(to_process, mode=notify_mode)
        print("\n" + "=" * 60)
        print(f"[DRY-RUN] 전송 예정 메시지 {len(messages)}개 (기사 {len(to_process)}건)")
        print("=" * 60)
        for idx, msg in enumerate(messages, start=1):
            print(f"\n--- Message {idx} ---")
            print(msg)
        print("\n" + "=" * 60)
        return 0

    if not to_process:
        if dropped_by_gemini:
            store.mark_seen(dropped_by_gemini)
        logging.info("Gemini 검증 후 보낼 신규 소식이 없습니다.")
        return 0

    notifier = TelegramNotifier(
        bot_token=settings.telegram_bot_token,
        chat_id=settings.telegram_chat_id,
        timeout=settings.request_timeout,
    )
    sent_count = notifier.send_news(to_process, mode=notify_mode)
    # 제외된 오탐 기사도 DB에 기록해 다음 실행 시 토큰 중복 소모 방지
    store.mark_seen([*to_process, *dropped_by_gemini])
    logging.info(
        "전송 완료: 메시지 %d개 (발송 %d건 + 제외기록 %d건)",
        sent_count,
        len(to_process),
        len(dropped_by_gemini),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
