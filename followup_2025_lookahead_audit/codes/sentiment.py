import os
import pandas as pd
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from openai import OpenAI

# =========================
# 1) API 키
# =========================
# API 키는 환경변수에서 읽습니다:  export OPENAI_API_KEY="sk-..."
client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])

# =========================
# 2) 파일 경로
# =========================
EXCEL_PATH = "/Users/tigon2/Downloads/비즈랩/data/pre:in:after:dayoff/2510_labeled.xlsx"
OUTPUT_PATH = "/Users/tigon2/Downloads/비즈랩/data/sentiment/2510_sentiment.xlsx"

# =========================
# 3) 설정
# =========================
MODEL_NAME = "gpt-4.1-nano-2025-04-14"
MAX_WORKERS = 3
SAMPLE_SIZE = None
SAVE_INTERVAL = 100
RANDOM_STATE = 42

# =========================
# 4) 텍스트 정리
# =========================
def clean_text(x):
    x = str(x or "").strip()
    if x.lower() == "nan":
        return ""
    return x

def is_invalid_text(x):
    x = clean_text(x)
    if not x:
        return True

    lowered = x.lower()
    bad_values = {
        "404", "404 not found", "not found",
        "none", "null", "nan", "na",
        "없음", "error", "err"
    }

    if lowered in bad_values:
        return True
    if "404" in lowered:
        return True

    return False

# =========================
# 5) 프롬프트
# =========================
def make_prompt_exact(company: str, exact: str) -> str:
    return f"""
역할: {company} 단기 주가 영향 분석

규칙:
1. 숫자 하나(-1, 0, 1)만 출력. (설명 금지)
2. 호재는 1, 악재는 -1.
3. 아주 미세한 방향성이라도 있으면 1/-1 선택. 
4. 0은 기업과 관련이 없거나 판단 근거가 전무할 때만 사용.

문장: {exact}
""".strip()

def make_prompt_context(company: str, exact: str, context: str) -> str:
    return f"""
역할: 문맥 기반 {company} 주가 영향 재판단

규칙:
1. 숫자 하나(-1, 0, 1)만 출력. (설명 금지)
2. 1차에서 모호했던 건이므로, 문맥을 분석해 1 또는 -1을 최대한 도출할 것.
3. 잠재적 리스크(비용 증가, 불확실성, 업황 악화) 감지 시 -1 우선 고려.

핵심 문장: {exact}
문맥: {context[:600]}
""".strip()

# =========================
# 6) 파싱
# =========================
def parse_label(text: str) -> int:
    if not text:
        return 0

    first = str(text).strip().splitlines()[0].strip()

    if first.startswith("-1"):
        return -1
    if first.startswith("1"):
        return 1
    if first.startswith("0"):
        return 0

    return 0

# =========================
# 7) GPT 호출
# =========================
def call_gpt(prompt: str):
    response = client.chat.completions.create(
        model=MODEL_NAME,
        temperature=0,
        max_tokens=5,
        messages=[{"role": "user", "content": prompt}]
    )

    text = (response.choices[0].message.content or "").strip()

    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0

    if getattr(response, "usage", None):
        prompt_tokens = getattr(response.usage, "prompt_tokens", 0) or 0
        completion_tokens = getattr(response.usage, "completion_tokens", 0) or 0
        total_tokens = getattr(response.usage, "total_tokens", 0) or 0

    return text, prompt_tokens, completion_tokens, total_tokens

# =========================
# 8) 행 처리
# =========================
def analyze_row(idx, row):
    company = clean_text(row.get("matched_company", ""))
    exact = clean_text(row.get("company_exact_sentences", ""))
    context = clean_text(row.get("company_context", ""))

    row_prompt_tokens = 0
    row_completion_tokens = 0
    row_total_tokens = 0

    if is_invalid_text(company):
        return idx, 0, row_prompt_tokens, row_completion_tokens, row_total_tokens

    if is_invalid_text(exact):
        return idx, 0, row_prompt_tokens, row_completion_tokens, row_total_tokens

    try:
        raw1, p1, c1, t1 = call_gpt(make_prompt_exact(company, exact))
        row_prompt_tokens += p1
        row_completion_tokens += c1
        row_total_tokens += t1

        label1 = parse_label(raw1)

        if label1 == 0 and not is_invalid_text(context):
            raw2, p2, c2, t2 = call_gpt(make_prompt_context(company, exact, context))
            row_prompt_tokens += p2
            row_completion_tokens += c2
            row_total_tokens += t2

            label2 = parse_label(raw2)
            return idx, label2, row_prompt_tokens, row_completion_tokens, row_total_tokens

        return idx, label1, row_prompt_tokens, row_completion_tokens, row_total_tokens

    except Exception as e:
        print(f"API ERROR at idx {idx}: {e}")
        return idx, 0, row_prompt_tokens, row_completion_tokens, row_total_tokens

# =========================
# 9) 데이터 로드 + 전처리 먼저
# =========================
program_start = time.time()

df = pd.read_excel(EXCEL_PATH)

for col in ["matched_company", "company_exact_sentences", "company_context"]:
    df[col] = df[col].apply(clean_text)

df = df[~df["company_exact_sentences"].apply(is_invalid_text)]
df = df[~df["matched_company"].apply(is_invalid_text)]
df.loc[df["company_context"].apply(is_invalid_text), "company_context"] = ""

print("전처리 후 행 수:", len(df))

if SAMPLE_SIZE is not None:
    if len(df) < SAMPLE_SIZE:
        raise ValueError(f"전처리 후 행 수가 {len(df)}개라서 SAMPLE_SIZE={SAMPLE_SIZE}보다 적습니다.")
    df = df.sample(n=SAMPLE_SIZE, random_state=RANDOM_STATE).copy()
else:
    df = df.copy()

df["gpt_sentiment"] = 0
df["prompt_tokens"] = 0
df["completion_tokens"] = 0
df["total_tokens"] = 0

# =========================
# 10) 병렬 처리
# =========================
done = 0
process_start = time.time()

with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
    futures = {
        executor.submit(analyze_row, idx, row): idx
        for idx, row in df.iterrows()
    }

    for future in as_completed(futures):
        idx, label, p_tok, c_tok, t_tok = future.result()

        df.at[idx, "gpt_sentiment"] = label
        df.at[idx, "prompt_tokens"] = p_tok
        df.at[idx, "completion_tokens"] = c_tok
        df.at[idx, "total_tokens"] = t_tok

        done += 1

        if done % SAVE_INTERVAL == 0:
            df.to_excel(OUTPUT_PATH, index=False)

        if done % 500 == 0:
            print(f"{done}개 저장 완료")

process_end = time.time()

# =========================
# 11) 최종 저장
# =========================
df.to_excel(OUTPUT_PATH, index=False)

# =========================
# 12) 결과 분포 출력
# =========================
counts = df["gpt_sentiment"].value_counts().reindex([-1, 0, 1], fill_value=0)
print(f"-1    {counts[-1]}")
print(f"0     {counts[0]}")
print(f"1     {counts[1]}")

# =========================
# 13) 토큰 사용량 출력
# =========================
sum_prompt = int(df["prompt_tokens"].sum())
sum_completion = int(df["completion_tokens"].sum())
sum_total = int(df["total_tokens"].sum())

print("\n토큰 사용량")
print(f"prompt_tokens      {sum_prompt}")
print(f"completion_tokens  {sum_completion}")
print(f"total_tokens       {sum_total}")

print("\n행당 평균 토큰")
print(f"avg_prompt_tokens      {df['prompt_tokens'].mean():.2f}")
print(f"avg_completion_tokens  {df['completion_tokens'].mean():.2f}")
print(f"avg_total_tokens       {df['total_tokens'].mean():.2f}")

# =========================
# 14) 시간 출력
# =========================
program_end = time.time()

process_seconds = process_end - process_start
program_seconds = program_end - program_start

hours = int(process_seconds // 3600)
minutes = int((process_seconds % 3600) // 60)
seconds = process_seconds % 60

print("\n실행 시간")
print(f"GPT 처리 시간: {hours}시간 {minutes}분 {seconds:.2f}초")
print(f"전체 실행 시간: {program_seconds:.2f}초")

if len(df) > 0:
    print(f"행당 평균 처리 시간: {process_seconds / len(df):.2f}초")
    print(f"초당 처리 행 수: {len(df) / process_seconds:.2f}")