# nginx 설정 사본

**여기 있는 파일은 사본이다. 고쳐도 아무 일도 일어나지 않는다.**
실제로 도는 것은 아래 자리에 있다.

| 이 폴더 | 실제 자리 |
|---|---|
| `site-pikmin-diary.conf` | `/etc/nginx/sites-available/pikmin-diary` |
| `cloudflare-realip.conf` | `/etc/nginx/conf.d/cloudflare-realip.conf` |
| `pikmin-badbots.conf` | `/etc/nginx/conf.d/pikmin-badbots.conf` |
| `pikmin-proxy.conf` | `/etc/nginx/snippets/pikmin-proxy.conf` |

두는 이유는 하나다. 서버를 다시 세울 때 **무엇을 왜 그렇게 해뒀는지**
기억할 방법이 여기밖에 없다. 각 파일 안에 이유를 적어뒀으니 그대로 옮기면 된다.

## 고칠 때

```bash
sudo cp deploy/nginx/<파일> <실제 자리>
sudo nginx -t          # 반드시 먼저
sudo systemctl reload nginx
```

`nginx -t` 를 건너뛰면 reload 가 실패하면서 사이트가 그대로 멈춰 있을 수 있다.

## 세 가지만 기억한다

1. **`X-Forwarded-For` 는 덧붙이지 말고 덮어쓴다.**
   `$proxy_add_x_forwarded_for` 로 되돌리면 IP 차단이 조용히 무력화된다.
   화면에는 아무 표시도 나지 않는다.

2. **Cloudflare 뒤에서는 `return 444` 를 쓰지 않는다.**
   Cloudflare 가 원본 장애로 받아들여서 워커가 「사이트가 멈춰 있습니다」 를 띄운다.

3. **`/.well-known/` 을 막으면 두 달 뒤 HTTPS 가 죽는다.**
   인증서 갱신 통로다. 점파일 차단 규칙에서 반드시 뺀다.

`tests/test_client_ip.py` 가 이 셋을 지킨다. 설정을 고치고 테스트를 돌리면
어긋난 것을 바로 알려준다.
