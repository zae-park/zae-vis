# 다른 기기의 브라우저에서 쓰기 (원격 접속)

zaevis 서버는 기본으로 이 컴퓨터만 받습니다. 원격 접속을 켜면 휴대폰이나 다른 PC의 브라우저에서도 같은 웹 앱을 열 수 있습니다. 처음 한 번 접속 토큰으로 로그인하면 됩니다. 이 문서는 그 1단계를 설명합니다. 집이나 회사의 컴퓨터가 켜져 있어야 합니다. 서버를 클라우드로 옮기는 2단계 설계는 맨 아래에 있습니다.

## 1. 켜기

zaevis가 도는 컴퓨터의 터미널에서:

```bash
zaevis remote host add mybox.tail1234.ts.net
```

```bash
zaevis remote on
```

```bash
zaevis stop && zaevis start
```

`remote on`은 처음 한 번 접속 토큰을 보여 줍니다. 그 뒤로는 끝 네 글자만 보입니다. 잃어버렸거나 새로 만들려면 `zaevis remote token`을 실행합니다. 토큰을 새로 만들면 로그인해 둔 브라우저도 모두 로그아웃됩니다. 상태는 `zaevis remote`로 보고, 끄려면 `zaevis remote off`입니다.

- `host add`에는 브라우저 주소창에 칠 이름을 넣습니다. 목록에 없는 이름으로 오는 요청은 거절합니다(DNS rebinding 방어).
- 서버는 계속 `127.0.0.1`에서만 듣습니다. 바깥과는 같은 컴퓨터의 터널(아래 2)이 HTTPS로 이어 줍니다.
- 같은 와이파이에서 터널 없이 `http://192.168.x.x:4710`으로 열려면 `zaevis remote bind all`과 `zaevis remote host add 192.168.x.x`를 씁니다. 이때는 암호화가 없으니 집 안 네트워크에서만 쓰세요.

## 2. 터널 (HTTPS)

**Tailscale (내 기기끼리만, 권장)**: 두 기기에 Tailscale을 깔고 같은 계정으로 로그인한 뒤, zaevis가 도는 컴퓨터에서:

```bash
tailscale serve --bg 4710
```

이제 `https://<컴퓨터 이름>.<tailnet>.ts.net`이 열립니다. 이 이름을 `zaevis remote host add`에 넣습니다. 인터넷 전체에는 공개되지 않고 내 tailnet 기기만 들어옵니다.

**Cloudflare Tunnel (어디서나)**: `cloudflared tunnel`로 내 도메인의 이름(예: `zaevis.example.com`)을 `http://127.0.0.1:4710`에 잇고, 그 이름을 `host add`에 넣습니다. 인터넷에 공개되는 주소이므로, 가능하면 Cloudflare Access로 한 겹 더 막으세요.

## 3. 로그인

**먼저 확인**: 다른 기기의 브라우저에서 `https://<그 주소>/api/auth`를 열어 `{"required":true,"ok":false}`가 나오는지 봅니다. `required`가 `false`면 터널이 요청을 이 컴퓨터의 로컬 요청처럼 넘기고 있다는 뜻입니다(Host를 바꾸고 `X-Forwarded-For`를 붙이지 않음). 그 상태로는 토큰 없이 열리니, 터널 설정에서 원래 Host를 넘기거나 프록시 헤더를 켜세요. Tailscale Serve와 cloudflared는 기본으로 `X-Forwarded-For`를 붙입니다.

브라우저로 그 주소를 열면 "이 기기에서 zaevis 쓰기" 화면이 뜹니다. 토큰을 넣으면 그 브라우저는 30일 동안 기억합니다. 스크립트나 CLI에서는 `Authorization: Bearer <토큰>` 헤더를 씁니다.

## 보안 모델 (`server/src/remote.ts`)

- 원격 접속이 꺼져 있으면 지금까지와 같습니다. 로컬 Host·Origin만 받고, 쓰기 요청에는 `x-zaevis` 헤더가 있어야 합니다.
- 켜져 있으면 **다른 기기에서 온 요청**에 토큰을 요구합니다. 다른 기기에서 온 요청이란 다음 중 하나라도 맞는 요청입니다. 터널은 이 컴퓨터 안에서 접속하므로, 소켓 주소만으로는 판단하지 않습니다.
  - 소켓이 루프백이 아님
  - 프록시 헤더(`X-Forwarded-For`, `Forwarded`, `Cf-Connecting-Ip`, `X-Real-Ip`, `Tailscale-User-Login`)가 있음
  - Host가 로컬 이름이 아님
  같은 컴퓨터의 데스크톱 앱과 CLI는 그대로 토큰 없이 씁니다.
- 브라우저는 `POST /api/login {token}`으로 쿠키를 받습니다. 쿠키 값은 토큰이 아니라 토큰의 HMAC이고, `HttpOnly; SameSite=Strict`이며 HTTPS 뒤에서는 `Secure`입니다. 토큰을 바꾸면 쿠키는 모두 무효가 됩니다.
- 토큰을 틀리면 한 주소당 10분에 5번까지 시도할 수 있고, 그 뒤로는 막습니다. 터널 뒤에서는 `Cf-Connecting-Ip`·`X-Forwarded-For`의 첫 주소로 셉니다.
- 웹 앱 파일(`/`, JS·CSS·폰트)과 `/api/auth`, `/api/login`, `/api/logout`은 토큰 없이 열립니다. 나머지 `/api/*`는 모두 막습니다.
- 토큰은 `$ZAEVIS_HOME/secrets.json`(0600)의 `remote:token`에 두고, API로는 내보내지 않습니다.
- 원격 접속은 이 컴퓨터의 기록 전체를 보여 줍니다. 토큰은 비밀번호처럼 다루세요.

## 2단계 설계: 서버를 클라우드로

1단계에서는 컴퓨터가 꺼지면 접속도 끊깁니다. 2단계는 서버를 클라우드에 두고, 각 컴퓨터에는 **수집기**만 남깁니다.

```
[내 Mac·PC]                                    [클라우드]
 수집기 (daily.ts의 collect 부분)   ──HTTPS──►  zaevis 서버 (main.ts)
  git · 셸 이력 · 에이전트 세션 · 전사본          worklog 저장, 색인(AutoRAG), 정리·질문·리포트
  redact()로 가린 뒤 올림                        브라우저 웹 앱 + 로그인
```

- **수집기**: 지금의 `collect()`가 만드는 `sources/<소스>/<날짜>.md`를 그대로 올립니다. 새 API `PUT /api/sources/:name/:day`가 필요하고, 같은 날 파일은 덮어씁니다. 업로드 전에 `redact()`를 다시 거칩니다. 개인 기록이 이 컴퓨터를 떠나는 첫 지점이라 마스킹이 전제 조건입니다. 녹음은 원본을 올리거나 수집기에서 전사한 글만 올리도록 고를 수 있게 합니다.
- **인증**: 1단계의 토큰을 기기별 토큰으로 넓힙니다. 기기마다 하나씩 두고, 따로 끊을 수 있게 합니다.
- **정리·질문**: 지금은 로그인된 CLI 에이전트(Claude Code 등)를 이 컴퓨터에서 부릅니다. 클라우드에는 그 로그인이 없으니 API 모델을 씁니다. 키는 서버의 secrets에 둡니다. OpenRouter 경로(`chatText`, `applyPlan`)가 이미 있어서 그 위에 Claude API를 더하면 됩니다.
- **전사·임베딩**: whisperX와 minsync(Metal)는 GPU가 있는 서버에서 돌리거나, 수집기 쪽에서 돌린 결과만 올립니다.
- **저장**: worklog는 서버 디스크에 둡니다. 디스크 암호화와 백업이 필요합니다. 데이터를 지우는 기능도 있어야 합니다.
