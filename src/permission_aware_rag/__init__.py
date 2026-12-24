import logging

LOGGERS_THAT_REPEAT_THE_ANSWER = ("httpx", "httpcore.http11")


def _is_httpcore_send_record(record: logging.LogRecord) -> bool:
    return record.getMessage().startswith("send_request_")


for _name in LOGGERS_THAT_REPEAT_THE_ANSWER:
    logging.getLogger(_name).addFilter(_is_httpcore_send_record)
