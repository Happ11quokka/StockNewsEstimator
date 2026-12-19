# 미국 문항 (Finance Agent 공개 50문항)

원본: https://github.com/vals-ai/finance-agent, 커밋 `72239d10448c9dc9654f30466372fc932f8b509f`, `data/public.csv`
(SHA-256 `901e8cff562819007d43ff0c10b43b2e386481eb40f2157ba18da8fbbe05bff5`). MIT 라이선스이고 고지문은 이 폴더의 `LICENSE` 다.

문항, 정답, 채점 기준은 이 레포에 넣지 않고 위 커밋에서 받아 해시를 확인한다. 이유는 둘이다.

- 이 레포는 공개라, 넣으면 웹 검색에 걸릴 정답 사본이 하나 더 생긴다.
- 해시로 원본과 한 글자도 다르지 않다는 것을 확인할 수 있다. 다르면 실행하지 않는다.

```
uv run xcheck research-eval fetch-us                    # 고정한 커밋에서 받기
uv run xcheck research-eval fetch-us --from public.csv  # 이미 받은 파일 쓰기(해시는 똑같이 확인)
```

문항 ID 는 원본의 행 순서대로 `us-01` ~ `us-50` 이다.
