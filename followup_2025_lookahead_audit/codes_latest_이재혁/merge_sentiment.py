import pandas as pd
import glob
import os

input_folder = "/Users/tigon2/Downloads/비즈랩/data/sentiment"
output_folder = "/Users/tigon2/Downloads/비즈랩/data"

output_path = os.path.join(output_folder, "merged_sentiment.xlsx")

files = glob.glob(os.path.join(input_folder, "*.xlsx"))

df_list = []

for file in files:
    filename = os.path.basename(file)

    # 임시 엑셀 파일 제외
    if filename.startswith("~$"):
        continue

    try:
        df = pd.read_excel(file, engine="openpyxl")
        df["source_file"] = filename
        df_list.append(df)
        print("읽음:", filename)

    except Exception as e:
        print("건너뜀:", filename, "| 이유:", e)

if not df_list:
    raise ValueError("읽을 수 있는 엑셀 파일이 없습니다.")

merged_df = pd.concat(df_list, ignore_index=True)

merged_df.to_excel(output_path, index=False)

print("저장 완료:", output_path)
print("합쳐진 크기:", merged_df.shape)