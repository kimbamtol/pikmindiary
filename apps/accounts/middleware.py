"""사용자/IP 차단 미들웨어"""
from django.http import HttpResponseForbidden

from .models import UserBan


class BanCheckMiddleware:
    """요청마다 사용자/IP 차단 여부를 확인하는 미들웨어"""

    # 차단되어도 접근 가능한 경로 (로그아웃 등)
    EXEMPT_PATHS = ['/accounts/logout/', '/static/', '/media/']

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # 정적 파일 등은 스킵
        if any(request.path.startswith(p) for p in self.EXEMPT_PATHS):
            return self.get_response(request)

        # IP 차단 확인
        ip = self._get_client_ip(request)
        if ip and UserBan.is_ip_banned(ip):
            return HttpResponseForbidden(
                '<h1>접근이 제한되었습니다</h1>'
                '<p>이용이 정지된 상태입니다. 문의사항은 관리자에게 연락해주세요.</p>'
            )

        # 로그인 사용자 차단 확인
        if request.user.is_authenticated and UserBan.is_user_banned(request.user):
            return HttpResponseForbidden(
                '<h1>접근이 제한되었습니다</h1>'
                '<p>이용이 정지된 상태입니다. 문의사항은 관리자에게 연락해주세요.</p>'
            )

        return self.get_response(request)

    def _get_client_ip(self, request):
        # X-Forwarded-For 의 맨 앞 값을 믿는다. 이게 안전한 이유는 nginx 가
        # 이 헤더를 통째로 덮어쓰기 때문이다 (snippets/pikmin-proxy.conf 의
        # `proxy_set_header X-Forwarded-For $remote_addr;`).
        #
        # nginx 기본값인 $proxy_add_x_forwarded_for 로 되돌리면 방문자가 보낸
        # 값 뒤에 주소가 덧붙는 구조가 되고, 맨 앞 값을 방문자가 정할 수 있게
        # 된다. 즉 차단당한 사람이 헤더 한 줄로 차단을 빠져나간다.
        # 2026-12-02 에 실제로 재현해서 확인했다.
        #
        # 그 $remote_addr 은 conf.d/cloudflare-realip.conf 가 CF-Connecting-IP
        # 에서 가져온 진짜 방문자 주소다. Cloudflare 는 이 헤더를 직접 덮어쓰고,
        # 방문자가 흉내내서 보내면 Cloudflare 가 오류 1000 으로 막는다.
        #
        # 서버 쪽 두 파일이 이 함수의 전제다. 둘 중 하나가 사라지면
        # IP 차단이 조용히 무력화된다.
        x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
        if x_forwarded_for:
            return x_forwarded_for.split(',')[0].strip()
        return request.META.get('REMOTE_ADDR')
