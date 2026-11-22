-- 자동 생성: scripts/make_verify_fixture.py (원본 해커톤 DART DB 조각)
BEGIN;
INSERT INTO documents VALUES('20230814002651','00877059','삼성바이오로직스','periodic','half','반기보고서 (2023.06)','2023.06','20230814','삼성바이오로직스',0,2023,6,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/periodic/삼성바이오로직스/20230814002651_half_2023_06','20230814002651.xml',1);
INSERT INTO documents VALUES('20230830800295','00877059','삼성바이오로직스','exchange','투자판단관련주요경영사항','[기재정정]투자판단관련주요경영사항','투자판단관련주요경영사항','20230830','삼성바이오로직스',1,NULL,NULL,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/exchange/삼성바이오로직스/20230830800295','20230830800295.xml',1);
INSERT INTO documents VALUES('20230830800318','00877059','삼성바이오로직스','exchange','투자판단관련주요경영사항','[기재정정]투자판단관련주요경영사항','투자판단관련주요경영사항','20230830','삼성바이오로직스',1,NULL,NULL,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/exchange/삼성바이오로직스/20230830800318','20230830800318.xml',1);
INSERT INTO documents VALUES('20230831800001','00877059','삼성바이오로직스','exchange','단일판매공급계약체결','[기재정정]단일판매ㆍ공급계약체결','단일판매ㆍ공급계약체결','20230831','삼성바이오로직스',1,NULL,NULL,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/exchange/삼성바이오로직스/20230831800001','20230831800001.xml',1);
INSERT INTO documents VALUES('20230918800025','00877059','삼성바이오로직스','exchange','단일판매공급계약체결','단일판매ㆍ공급계약체결','단일판매ㆍ공급계약체결','20230918','삼성바이오로직스',0,NULL,NULL,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/exchange/삼성바이오로직스/20230918800025','20230918800025.xml',1);
INSERT INTO documents VALUES('20230925800301','00877059','삼성바이오로직스','exchange','단일판매공급계약체결','[기재정정]단일판매ㆍ공급계약체결','단일판매ㆍ공급계약체결','20230925','삼성바이오로직스',1,NULL,NULL,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/exchange/삼성바이오로직스/20230925800301','20230925800301.xml',1);
INSERT INTO exchange_fields VALUES('20230830800295',NULL,1,'정정일자','2023-08-30',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230830800295','1',2,'1. 정정관련 공시서류','투자판단 관련 주요경영사항',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230830800295','2',3,'2. 정정관련 공시서류제출일','2021-12-23',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230830800295','3',4,'3. 정정사유','고객사와의 협의에 따른 계약기간 및 유보일자 변경',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230830800295','4',7,'정정항목','2. 주요내용
4) 계약기간',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230830800295','4',7,'정정전','2021.10.30 ~ 2023.08.31',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230830800295','4',7,'정정후','2021.10.30 ~ 2023.11.30',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230830800295','4',8,'정정항목','4. 기타 투자판단과 관련한
중요사항',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230830800295','4',8,'정정전','- 계약상대는 경영상 비밀
유지사유로 2023년 8월
31일 이전 공개될 예정
이며, 해당 일자는 추후
변동 가능함',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230830800295','4',8,'정정후','- 계약상대는 경영상 비밀
유지사유로 2023년 11월
30일 이전 공개될 예정
이며, 해당 일자는 추후
변동 가능함',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230830800295','4',9,'정정항목','【공시유보 관련사항】
3. 유보기한',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230830800295','4',9,'정정전','2023-08-31',NULL,'date','matrix');
INSERT INTO exchange_fields VALUES('20230830800295','4',9,'정정후','2023-11-30',NULL,'date','matrix');
INSERT INTO exchange_fields VALUES('20230830800295',NULL,10,'정정신고(보고)','-',NULL,'na','fullwidth');
INSERT INTO exchange_fields VALUES('20230830800295','1',11,'1. 제목','바이오의약품 위탁생산계약 의향서 체결',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230830800295','2',12,'2. 주요내용','1) 계약 상대방 : 유럽 소재 제약사

2) 계약 금액 : 91,369,732,137원

3) 의향서 체결일자 : 2021.10.30

4) 계약기간 : 2021.10.30 ~ 2023.11.30',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230830800295','3',13,'3. 이사회결의일(결정일) 또는 사실확인일','2022-03-30',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230830800295','3',14,'참석(명)','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230830800295','3',15,'불참(명)','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230830800295','3',16,'- 감사(사외이사가 아닌 감사위원) 참석여부','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230830800295','4',18,'4. 기타 투자판단과 관련한 중요사항','- 당사는 2021년 10월 30일 위탁생산계약 의향서를 체결하였고, 2021년 12월 23일

계약상 특정조건이 충족함에 따라 공시를 진행함

- 상기 계약금액은 직전 공시금액 USD 56,581,000에서 고객사의 요청으로 USD 20,122,939

증가한 확정 금액 USD 76,703,939에 2021년 12월 23일 최초 매매기준율

(USD/KRW 1,191.20)을 적용한 금액임

- 상기 계약 금액은 당사의 최근사업연도 매출액(1,164,776,873,641원)의 7.84%에

해당하는 금액임

- 상기 계약 금액은 양사간 계약상 구속력이 있으며, 향후 본계약을 체결할 경우

확정된 내용을 공시할 예정임

- 계약상대는 경영상 비밀유지 사유로 2023년 11월 30일 이전 공개될 예정이며,

해당 일자는 추후 변동 가능함',NULL,'text','fullwidth');
INSERT INTO exchange_fields VALUES('20230830800295',NULL,19,'※ 관련공시','2021-12-23 투자판단 관련 주요경영사항
2022-03-31 투자판단 관련 주요경영사항
2022-06-30 투자판단 관련 주요경영사항
2022-09-13 투자판단 관련 주요경영사항
2022-12-28 투자판단 관련 주요경영사항
2023-03-28 투자판단 관련 주요경영사항
2023-06-29 투자판단 관련 주요경영사항',NULL,'text','link');
INSERT INTO exchange_fields VALUES('20230830800295','1',20,'1. 유보사항','계약 상대방',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230830800295','2',21,'2. 유보사유','경영상 비밀유지',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230830800295','3',22,'3. 유보기한','2023-11-30',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230830800318',NULL,1,'정정일자','2023-08-30',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230830800318','1',2,'1. 정정관련 공시서류','투자판단 관련 주요경영사항',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230830800318','2',3,'2. 정정관련 공시서류제출일','2022-04-25',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230830800318','3',4,'3. 정정사유','고객사와의 협의에 따른 계약기간 및 유보일자 변경',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230830800318','4',7,'정정항목','2. 주요내용
4) 계약기간',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230830800318','4',7,'정정전','2022.04.25 ~ 2023.08.31',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230830800318','4',7,'정정후','2022.04.25 ~ 2023.11.30',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230830800318','4',8,'정정항목','4. 기타 투자판단과 관련한
중요사항',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230830800318','4',8,'정정전','- 계약상대는 경영상 비밀
유지사유로 2023년 8월
31일 이전 공개될 예정
이며, 해당일자는 추후
변동 가능함',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230830800318','4',8,'정정후','- 계약상대는 경영상 비밀
유지사유로 2023년 11월
30일 이전 공개될 예정
이며, 해당일자는 추후
변동 가능함',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230830800318','4',9,'정정항목','【공시유보 관련사항】
3. 유보기한',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230830800318','4',9,'정정전','2023-08-31',NULL,'date','matrix');
INSERT INTO exchange_fields VALUES('20230830800318','4',9,'정정후','2023-11-30',NULL,'date','matrix');
INSERT INTO exchange_fields VALUES('20230830800318',NULL,10,'정정신고(보고)','-',NULL,'na','fullwidth');
INSERT INTO exchange_fields VALUES('20230830800318','1',11,'1. 제목','바이오의약품 위탁생산계약 의향서 체결',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230830800318','2',12,'2. 주요내용','1) 계약 상대방 : 유럽 소재 제약사

2) 계약 금액 : 154,093,728,300원

3) 의향서 체결일자 : 2022.04.25

4) 계약기간 : 2022.04.25 ~ 2023.11.30',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230830800318','3',13,'3. 이사회결의일(결정일) 또는 사실확인일','2022-04-25',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230830800318','3',14,'참석(명)','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230830800318','3',15,'불참(명)','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230830800318','3',16,'- 감사(사외이사가 아닌 감사위원) 참석여부','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230830800318','4',18,'4. 기타 투자판단과 관련한 중요사항','- 상기 계약 금액은 확정 계약금액 USD 124,099,000에 2022년 4월 25일 최초매매기준율

(USD/KRW 1,241.70)을 적용한 금액이며, 당사의 최근사업연도 매출액

(1,568,006,928,039원)의 9.38%에 해당하는 금액임

- 상기 계약 금액은 양사간 계약상 구속력이 있으며, 향후 본계약을 체결할 경우

확정된 내용을 공시할 예정임

- 계약상대는 경영상 비밀유지 사유로 2023년 11월 30일 이전 공개될 예정이며,

해당 일자는 추후 변동 가능함',NULL,'text','fullwidth');
INSERT INTO exchange_fields VALUES('20230830800318',NULL,19,'※ 관련공시','2022-04-25 투자판단 관련 주요경영사항
2022-08-31 투자판단 관련 주요경영사항
2022-12-28 투자판단 관련 주요경영사항
2023-03-28 투자판단 관련 주요경영사항
2023-06-29 투자판단 관련 주요경영사항',NULL,'text','link');
INSERT INTO exchange_fields VALUES('20230830800318','1',20,'1. 유보사항','계약 상대방',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230830800318','2',21,'2. 유보사유','경영상 비밀유지',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230830800318','3',22,'3. 유보기한','2023-11-30',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230831800001',NULL,1,'정정일자','2023-08-29',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230831800001','1',2,'1. 정정관련 공시서류','단일판매·공급계약 체결',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230831800001','2',3,'2. 정정관련 공시서류제출일','2018-04-30',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230831800001','3',4,'3. 정정사유','고객사의 요청에 따른 계약금액 및 계약기간 변경',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230831800001','4',7,'정정항목','2. 계약내역
- 계약금액(원)',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230831800001','4',7,'정정전','483,671,400,240',483671400240.0,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230831800001','4',7,'정정후','491,975,789,920',491975789920.0,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230831800001','4',8,'정정항목','2. 계약내역
- 매출액대비(%)',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230831800001','4',8,'정정전','104.10',104.1,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230831800001','4',8,'정정후','105.89',105.89,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230831800001','4',9,'정정항목','5. 계약기간
- 종료일',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230831800001','4',9,'정정전','2025-12-31',NULL,'date','matrix');
INSERT INTO exchange_fields VALUES('20230831800001','4',9,'정정후','2027-12-31',NULL,'date','matrix');
INSERT INTO exchange_fields VALUES('20230831800001','4',10,'정정항목','8. 공시유보 관련내용
- 유보기한',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230831800001','4',10,'정정전','2025-12-31',NULL,'date','matrix');
INSERT INTO exchange_fields VALUES('20230831800001','4',10,'정정후','2027-12-31',NULL,'date','matrix');
INSERT INTO exchange_fields VALUES('20230831800001','4',11,'정정항목','9. 기타 투자판단과 관련한
중요사항',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230831800001','4',11,'정정전','- 상기 계약금액은 기존 공시
금액 (USD 381,939,752)에서
USD 67,485,448가 증가한
USD 449,425,200에서 최초
공시 기준일인 2018년 4월
30일의 최초 매매기준율
(1,076.20원/$)을 적용한
금액임.

- 계약상대는 경영상 비밀유지
사유로 2025년 12월 31일
이후 공개될 예정임.',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230831800001','4',11,'정정후','- 상기 계약금액은 기존 공시
금액 (USD 449,425,200)에서
USD 7,716,400가 증가한
USD 457,141,600에서 최초
공시 기준일인 2018년 4월
30일의 최초 매매기준율
(1,076.20원/$)을 적용한
금액임.

- 계약상대는 경영상 비밀유지
사유로 2027년 12월 31일
이후 공개될 예정임.',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230831800001',NULL,12,'정정신고(보고)','-',NULL,'na','fullwidth');
INSERT INTO exchange_fields VALUES('20230831800001','1',13,'1. 판매ㆍ공급계약 구분','기타 판매ㆍ공급계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230831800001','1',14,'- 체결계약명','의약품 위탁생산계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230831800001','2',15,'계약금액(원)','491,975,789,920',491975789920.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230831800001','2',16,'최근매출액(원)','464,629,334,143',464629334143.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230831800001','2',17,'매출액대비(%)','105.89',105.89,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230831800001','2',18,'대규모법인여부','해당',NULL,'text','rowspan');
INSERT INTO exchange_fields VALUES('20230831800001','3',19,'3. 계약상대','글로벌 제약사의 스위스 소재 자회사',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230831800001','3',20,'- 회사와의 관계','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230831800001','4',21,'4. 판매ㆍ공급지역','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230831800001','5',22,'시작일','2018-04-30',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230831800001','5',23,'종료일','2027-12-31',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230831800001','6',24,'6. 주요 계약조건','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230831800001','7',25,'7. 계약(수주)일자','2021-01-20',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230831800001','8',26,'유보사유','경영상 비밀유지',NULL,'text','rowspan');
INSERT INTO exchange_fields VALUES('20230831800001','8',27,'유보기한','2027-12-31',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230831800001','9',29,'9. 기타 투자판단과 관련한 중요사항','- 해당 계약은 상장 전 체결되어 2018년 4월 30일에 최초 공시한 ''단일판매ㆍ

공급계약 체결''에 대한 변경 계약건으로, 고객사 요청에 따른 수주물량 증가로

정정공시하는 건임.

- 상기 계약금액은 기존 공시금액 (USD 449,425,200)에서 USD 7,716,400가 증가한

USD 457,141,600에서 최초 공시 기준일인 2018년 4월 30일의 최초 매매기준율

(1,076.20원/$)을 적용한 금액임.

- 해당 계약의 확정 최소보장 계약금액은 고객사 수요증가 시 협의 후 추가로

증가할 수 있음.

- 상기 최근매출액은 최초 공시 당시의 직전 사업연도(2017년) 기준 매출액임.

- 상기 계약기간 종료일은 생산일정 등 계약조건 변경에 따라 변동 가능함.

- 계약상대는 경영상 비밀유지 사유로 2027년 12월 31일 이후 공개될 예정임.',NULL,'text','fullwidth');
INSERT INTO exchange_fields VALUES('20230831800001',NULL,30,'※ 관련공시','2018-04-30 단일판매ㆍ공급계약체결
2019-12-30 단일판매ㆍ공급계약체결
2021-01-20 단일판매ㆍ공급계약체결
2022-12-30 단일판매ㆍ공급계약체결',NULL,'text','link');
INSERT INTO exchange_fields VALUES('20230918800025','1',1,'1. 판매ㆍ공급계약 구분','기타 판매ㆍ공급계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230918800025','1',2,'- 체결계약명','의약품 위탁생산계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230918800025','2',3,'계약금액(원)','321,261,410,160',321261410160.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230918800025','2',4,'최근매출액(원)','3,001,295,197,683',3001295197683.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230918800025','2',5,'매출액대비(%)','10.70',10.7,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230918800025','2',6,'대규모법인여부','해당',NULL,'text','rowspan');
INSERT INTO exchange_fields VALUES('20230918800025','3',7,'3. 계약상대','SWORDS LABORATORIES UNLIMITED COMPANY, DUBLIN,
BOUDRY BRANCH',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230918800025','3',8,'- 회사와의 관계','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230918800025','4',9,'4. 판매ㆍ공급지역','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230918800025','5',10,'시작일','2023-09-17',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230918800025','5',11,'종료일','2030-12-31',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230918800025','6',12,'6. 주요 계약조건','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230918800025','7',13,'7. 계약(수주)일자','2023-09-17',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230918800025','8',14,'유보사유','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230918800025','8',15,'유보기한','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230918800025','9',17,'9. 기타 투자판단과 관련한 중요사항','- 상기 계약금액은 확정 계약금액(USD 241,986,600)에, 2023년 9월 18일 최초 매매기준율

(USD/KRW 1,327.60)을 적용한 금액임

- 상기 계약기간 종료일은 생산일정 등 계약조건 변경에 따라 변동 가능함',NULL,'text','fullwidth');
INSERT INTO exchange_fields VALUES('20230918800025',NULL,18,'※ 관련공시','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230925800301',NULL,1,'정정일자','2023-09-25',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230925800301','1',2,'1. 정정관련 공시서류','단일판매·공급계약 체결',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230925800301','2',3,'2. 정정관련 공시서류제출일','2023-09-18',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230925800301','3',4,'3. 정정사유','고객사의 요청에 따른 계약금액 변경',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230925800301','4',7,'정정항목','2. 계약내역
- 계약금액(원)',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230925800301','4',7,'정정전','321,261,410,160',321261410160.0,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230925800301','4',7,'정정후','359,295,822,560',359295822560.0,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230925800301','4',8,'정정항목','2. 계약내역
- 매출액대비(%)',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230925800301','4',8,'정정전','10.70',10.7,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230925800301','4',8,'정정후','11.97',11.97,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230925800301','4',9,'정정항목','9. 기타 투자판단과 관련한
중요사항',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230925800301','4',9,'정정전','- 상기 계약금액은 확정 계약
금액(USD 241,986,600)에,
2023년 9월 18일 최초 매매
기준율(USD/KRW 1,327.60)을
적용한 금액임',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230925800301','4',9,'정정후','- 상기 계약금액은 기존 공시
금액(USD 241,986,600)에서
USD 28,649,000가 증가한
USD 270,635,600에서 최초
공시 기준일인 2023년 9월
18일의 최초 매매기준율
(USD/KRW 1,327.60)을
적용한 금액임',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230925800301',NULL,10,'정정신고(보고)','-',NULL,'na','fullwidth');
INSERT INTO exchange_fields VALUES('20230925800301','1',11,'1. 판매ㆍ공급계약 구분','기타 판매ㆍ공급계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230925800301','1',12,'- 체결계약명','의약품 위탁생산계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230925800301','2',13,'계약금액(원)','359,295,822,560',359295822560.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230925800301','2',14,'최근매출액(원)','3,001,295,197,683',3001295197683.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230925800301','2',15,'매출액대비(%)','11.79',11.79,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230925800301','2',16,'대규모법인여부','해당',NULL,'text','rowspan');
INSERT INTO exchange_fields VALUES('20230925800301','3',17,'3. 계약상대','SWORDS LABORATORIES UNLIMITED COMPANY, DUBLIN,
BOUDRY BRANCH',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230925800301','3',18,'- 회사와의 관계','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230925800301','4',19,'4. 판매ㆍ공급지역','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230925800301','5',20,'시작일','2023-09-17',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230925800301','5',21,'종료일','2030-12-31',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230925800301','6',22,'6. 주요 계약조건','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230925800301','7',23,'7. 계약(수주)일자','2023-09-17',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230925800301','8',24,'유보사유','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230925800301','8',25,'유보기한','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230925800301','9',27,'9. 기타 투자판단과 관련한 중요사항','- 상기 계약금액은 기존 공시금액(USD 241,986,600)에서 USD 28,649,000가 증가한

USD 270,635,600에서 최초 공시 기준일인 2023년 9월 18일의 최초 매매기준율

(USD/KRW 1,327.60)을 적용한 금액임

- 상기 계약기간 종료일은 생산일정 등 계약조건 변경에 따라 변동 가능함',NULL,'text','fullwidth');
INSERT INTO exchange_fields VALUES('20230925800301',NULL,28,'※ 관련공시','2023-09-18 단일판매ㆍ공급계약체결',NULL,'text','link');
INSERT INTO corrections VALUES('20230830800295','exchange','00877059','20211223','exchange:2. 정정관련 공시서류제출일',NULL,'고객사와의 협의에 따른 계약기간 및 유보일자 변경','2. 정정관련 공시서류제출일');
INSERT INTO corrections VALUES('20230830800318','exchange','00877059','20220425','exchange:2. 정정관련 공시서류제출일',NULL,'고객사와의 협의에 따른 계약기간 및 유보일자 변경','2. 정정관련 공시서류제출일');
INSERT INTO corrections VALUES('20230831800001','exchange','00877059','20180430','exchange:2. 정정관련 공시서류제출일',NULL,'고객사의 요청에 따른 계약금액 및 계약기간 변경','2. 정정관련 공시서류제출일');
INSERT INTO corrections VALUES('20230925800301','exchange','00877059','20230918','exchange:2. 정정관련 공시서류제출일','20230918800025','고객사의 요청에 따른 계약금액 변경','2. 정정관련 공시서류제출일');
INSERT INTO correction_items VALUES('20230830800295',0,'2. 주요내용 4) 계약기간','고객사와의 협의에 따른 계약기간 및 유보일자 변경','2021.10.30 ~ 2023.08.31','2021.10.30 ~ 2023.11.30','text');
INSERT INTO correction_items VALUES('20230830800295',1,'4. 기타 투자판단과 관련한 중요사항','고객사와의 협의에 따른 계약기간 및 유보일자 변경','- 계약상대는 경영상 비밀 유지사유로 2023년 8월 31일 이전 공개될 예정 이며, 해당 일자는 추후 변동 가능함','- 계약상대는 경영상 비밀 유지사유로 2023년 11월 30일 이전 공개될 예정 이며, 해당 일자는 추후 변동 가능함','text');
INSERT INTO correction_items VALUES('20230830800295',2,'【공시유보 관련사항】 3. 유보기한','고객사와의 협의에 따른 계약기간 및 유보일자 변경','2023-08-31','2023-11-30','date');
INSERT INTO correction_items VALUES('20230830800318',0,'2. 주요내용 4) 계약기간','고객사와의 협의에 따른 계약기간 및 유보일자 변경','2022.04.25 ~ 2023.08.31','2022.04.25 ~ 2023.11.30','text');
INSERT INTO correction_items VALUES('20230830800318',1,'4. 기타 투자판단과 관련한 중요사항','고객사와의 협의에 따른 계약기간 및 유보일자 변경','- 계약상대는 경영상 비밀 유지사유로 2023년 8월 31일 이전 공개될 예정 이며, 해당일자는 추후 변동 가능함','- 계약상대는 경영상 비밀 유지사유로 2023년 11월 30일 이전 공개될 예정 이며, 해당일자는 추후 변동 가능함','text');
INSERT INTO correction_items VALUES('20230830800318',2,'【공시유보 관련사항】 3. 유보기한','고객사와의 협의에 따른 계약기간 및 유보일자 변경','2023-08-31','2023-11-30','date');
INSERT INTO correction_items VALUES('20230831800001',0,'2. 계약내역 - 계약금액(원)','고객사의 요청에 따른 계약금액 및 계약기간 변경','483,671,400,240','491,975,789,920','numeric');
INSERT INTO correction_items VALUES('20230831800001',1,'2. 계약내역 - 매출액대비(%)','고객사의 요청에 따른 계약금액 및 계약기간 변경','104.10','105.89','numeric');
INSERT INTO correction_items VALUES('20230831800001',2,'5. 계약기간 - 종료일','고객사의 요청에 따른 계약금액 및 계약기간 변경','2025-12-31','2027-12-31','date');
INSERT INTO correction_items VALUES('20230831800001',3,'8. 공시유보 관련내용 - 유보기한','고객사의 요청에 따른 계약금액 및 계약기간 변경','2025-12-31','2027-12-31','date');
INSERT INTO correction_items VALUES('20230831800001',4,'9. 기타 투자판단과 관련한 중요사항','고객사의 요청에 따른 계약금액 및 계약기간 변경','- 상기 계약금액은 기존 공시 금액 (USD 381,939,752)에서 USD 67,485,448가 증가한 USD 449,425,200에서 최초 공시 기준일인 2018년 4월 30일의 최초 매매기준율 (1,076.20원/$)을 적용한 금액임. - 계약상대는 경영상 비밀유지 사유로 2025년 12월 31일 이후 공개될 예정임.','- 상기 계약금액은 기존 공시 금액 (USD 449,425,200)에서 USD 7,716,400가 증가한 USD 457,141,600에서 최초 공시 기준일인 2018년 4월 30일의 최초 매매기준율 (1,076.20원/$)을 적용한 금액임. - 계약상대는 경영상 비밀유지 사유로 2027년 12월 31일 이후 공개될 예정임.','text');
INSERT INTO correction_items VALUES('20230925800301',0,'2. 계약내역 - 계약금액(원)','고객사의 요청에 따른 계약금액 변경','321,261,410,160','359,295,822,560','numeric');
INSERT INTO correction_items VALUES('20230925800301',1,'2. 계약내역 - 매출액대비(%)','고객사의 요청에 따른 계약금액 변경','10.70','11.97','numeric');
INSERT INTO correction_items VALUES('20230925800301',2,'9. 기타 투자판단과 관련한 중요사항','고객사의 요청에 따른 계약금액 변경','- 상기 계약금액은 확정 계약 금액(USD 241,986,600)에, 2023년 9월 18일 최초 매매 기준율(USD/KRW 1,327.60)을 적용한 금액임','- 상기 계약금액은 기존 공시 금액(USD 241,986,600)에서 USD 28,649,000가 증가한 USD 270,635,600에서 최초 공시 기준일인 2023년 9월 18일의 최초 매매기준율 (USD/KRW 1,327.60)을 적용한 금액임','text');
COMMIT;
