from http.server import ThreadingHTTPServer
import secrets
import errno

def local_server(handler):
    """Bind once on loopback, outside the browser restricted low ports."""
    for port in secrets.SystemRandom().sample(range(49152,65536),64):
        try:
            return ThreadingHTTPServer(("127.0.0.1",port), handler)
        except OSError as exc:
            if exc.errno not in (errno.EADDRINUSE,errno.EACCES,10048,10013):
                raise
    raise OSError("无法为工作台分配本机端口，请检查本机网络策略。")
