"""CLI entrypoint for collecting guitarist news and pushing to Telegram."""

from __future__ import annotations

import argparse
import logging
import sys

from src.collector import collect_news
from src.config import DB_PATH, load_artists, load_settings
from src.notifier import TelegramNotifier, format_messages
from src.storage import NewsStore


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
    max_items = args.max_items if args.max_items is not None else settings.max_items_per_run
    notify_mode = args.mode or settings.notify_mode
    enable_ko = False if args.no_ko else settings.enable_ko_news

    artists = load_artists(include_all=args.include_all, artist_filter=args.artist)
    if not artists:
        logging.error("수집 대상 아티스트가 없습니다. config/artists.json 또는 --artist 옵션을 확인하세요.")
        return 1

    logging.info(
        "수집 시작: 아티스트 %d명 | 최근 %d일 | 한국어 검색=%s",
        len(artists),
        days_lookback,
        "ON" if enable_ko else "OFF",
    )

    items = collect_news(
        artists=artists,
        days_lookback=days_lookback,
        enable_ko_news=enable_ko,
        request_timeout=settings.request_timeout,
        request_delay=settings.request_delay,
    )
    logging.info("수집된 관련 소식: %d건", len(items))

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

    notifier = TelegramNotifier(
        bot_token=settings.telegram_bot_token,
        chat_id=settings.telegram_chat_id,
        timeout=settings.request_timeout,
    )
    sent_count = notifier.send_news(to_process, mode=notify_mode)
    store.mark_seen(to_process)
    logging.info("전송 완료: 메시지 %d개 (기사 %d건 기록)", sent_count, len(to_process))
    return 0


if __name__ == "__main__":
    sys.exit(main())
