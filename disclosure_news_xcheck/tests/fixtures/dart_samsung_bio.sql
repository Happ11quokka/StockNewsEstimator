-- 자동 생성: scripts/make_verify_fixture.py (원본 해커톤 DART DB 조각)
BEGIN;
CREATE TABLE companies(corp_code TEXT PRIMARY KEY, stock_code TEXT, corp_name TEXT, listed_name TEXT,
  market TEXT, industry TEXT, sector TEXT, listing_date TEXT, fiscal_month TEXT, market_cap INTEGER,
  n_periodic INT, n_major INT, n_exchange INT, n_holding INT, note TEXT);
CREATE TABLE documents(rcept_no TEXT PRIMARY KEY, corp_code TEXT, corp_name TEXT, doc_group TEXT,
  doc_subtype TEXT, report_nm TEXT, report_nm_norm TEXT, rcept_dt TEXT, flr_nm TEXT,
  is_correction INT, base_year INT, base_month INT, dir_path TEXT, body_file TEXT, n_files INT);
CREATE TABLE exchange_fields(rcept_no TEXT, item_no TEXT, seq INT, label TEXT, value TEXT,
      value_num REAL, value_kind TEXT, extract_mode TEXT);
CREATE TABLE corrections(rcept_no TEXT PRIMARY KEY, doc_group TEXT, corp_code TEXT,
  orig_submit_date TEXT, orig_submit_date_src TEXT, orig_rcept_no TEXT, reason TEXT, label_seen TEXT);
CREATE TABLE correction_items(rcept_no TEXT, seq INT, item TEXT, reason TEXT,
  before_val TEXT, after_val TEXT, value_kind TEXT);
CREATE VIEW contract_events AS
        SELECT d.rcept_no, d.corp_code, d.report_nm, d.rcept_dt, d.doc_subtype,
               CASE WHEN d.is_correction=1 THEN '정정'
                    WHEN d.doc_subtype='단일판매공급계약해지' THEN '해지' ELSE '체결' END AS contract_status,
               MAX(CASE WHEN e.label LIKE '%체결계약명%' THEN e.value END) AS contract_name,
               MAX(CASE WHEN e.label LIKE '%계약상대%' AND e.label NOT LIKE '%관계%' THEN e.value END) AS counterparty,
               MAX(CASE WHEN e.label LIKE '계약금액%' THEN e.value_num END) AS amount_krw,
               MAX(CASE WHEN e.label LIKE '최근매출액%' THEN e.value_num END) AS recent_sales,
               MAX(CASE WHEN e.label LIKE '매출액대비%' THEN e.value_num END) AS sales_ratio,
               MAX(CASE WHEN e.label='시작일' THEN e.value END) AS start_date,
               MAX(CASE WHEN e.label='종료일' THEN e.value END) AS end_date,
               MAX(CASE WHEN e.label LIKE '%계약(수주)일자%' THEN e.value END) AS signing_date,
               MAX(CASE WHEN e.label LIKE '%유보사유%' THEN e.value END) AS withhold_reason,
               MAX(CASE WHEN e.label LIKE '%유보기한%' THEN e.value END) AS withhold_until
        FROM documents d JOIN exchange_fields e ON e.rcept_no = d.rcept_no
        WHERE d.doc_group='exchange' AND d.doc_subtype LIKE '단일판매공급계약%'
        GROUP BY d.rcept_no;
INSERT INTO companies VALUES('00102858','010130','고려아연','고려아연','KOSPI','소재','비철금속','1990-07-28','12월',224384,18,29,1,50,NULL);
INSERT INTO companies VALUES('00105855','010120','엘에스일렉트릭','LS ELECTRIC','KOSPI','산업재','전력기기','1994-07-11','12월',303000,14,6,24,13,NULL);
INSERT INTO companies VALUES('00105961','011070','LG이노텍','LG이노텍','KOSPI','IT','반도체·전자부품','2008-07-24','12월',147919,17,0,3,15,NULL);
INSERT INTO companies VALUES('00106641','000270','기아','기아','KOSPI','경기관련소비재','자동차·모빌리티','1973-07-21','12월',509489,15,11,0,4,NULL);
INSERT INTO companies VALUES('00106669','001430','세아베스틸지주','세아베스틸지주','KOSPI','소재','철강','1991-03-12','12월',12588,13,0,0,5,NULL);
INSERT INTO companies VALUES('00111704','042660','한화오션','한화오션','KOSPI','산업재','조선','2001-02-02','12월',269337,18,18,90,24,'[기재정정]분기보고서(2024.03) 1건 원본 XML 미제공으로 PDF/HTML 대체 수집');
INSERT INTO companies VALUES('00111722','006800','미래에셋증권','미래에셋증권','KOSPI','금융','금융·보험','1975-09-30','12월',206480,19,8,0,11,NULL);
INSERT INTO companies VALUES('00124540','047040','대우건설','대우건설','KOSPI','산업재','건설','2001-03-23','12월',62869,15,1,133,1,NULL);
INSERT INTO companies VALUES('00126256','032830','삼성생명','삼성생명','KOSPI','금융','금융·보험','2010-05-12','12월',636000,25,0,0,15,NULL);
INSERT INTO companies VALUES('00126308','028050','삼성E&A','삼성E&A','KOSPI','산업재','건설','1996-12-24','12월',93296,16,0,110,15,NULL);
INSERT INTO companies VALUES('00126362','006400','삼성SDI','삼성SDI','KOSPI','산업재','2차전지','1979-02-27','12월',344906,13,5,4,3,NULL);
INSERT INTO companies VALUES('00126371','009150','삼성전기','삼성전기','KOSPI','IT','반도체·전자부품','1979-02-27','12월',990438,14,0,0,6,NULL);
INSERT INTO companies VALUES('00126380','005930','삼성전자','삼성전자','KOSPI','IT','반도체·전자부품','1975-06-11','12월',14586465,13,19,2,66,NULL);
INSERT INTO companies VALUES('00126478','010140','삼성중공업','삼성중공업','KOSPI','산업재','조선','1994-01-28','12월',201520,16,0,75,9,NULL);
INSERT INTO companies VALUES('00126566','012450','한화에어로스페이스','한화에어로스페이스','KOSPI','산업재','방산·항공우주','1987-05-27','12월',504806,14,15,50,19,'2026.1Q 분기보고서 1건 원본 XML 미제공으로 PDF/HTML 대체 수집');
INSERT INTO companies VALUES('00139214','000810','삼성화재해상보험','삼성화재','KOSPI','금융','금융·보험','1975-06-30','12월',287530,21,0,0,5,NULL);
INSERT INTO companies VALUES('00139834','064400','LG씨엔에스','LG씨엔에스','KOSPI','IT','AI소프트웨어·플랫폼','2025-02-05','12월',62491,13,2,7,6,NULL);
INSERT INTO companies VALUES('00145880','004020','현대제철','현대제철','KOSPI','소재','철강','1987-05-23','12월',37031,13,0,1,16,NULL);
INSERT INTO companies VALUES('00148896','010060','OCI홀딩스','OCI홀딩스','KOSPI','소재','신재생에너지','1985-07-09','12월',46676,15,14,14,16,NULL);
INSERT INTO companies VALUES('00155319','005490','POSCO홀딩스','POSCO홀딩스','KOSPI','소재','철강','1988-06-10','12월',248026,14,2,0,4,NULL);
INSERT INTO companies VALUES('00159023','017670','SK텔레콤','SK텔레콤','KOSPI','커뮤니케이션서비스','통신','1989-11-07','12월',214790,13,14,0,6,NULL);
INSERT INTO companies VALUES('00159209','052690','한전기술','한전기술','KOSPI','산업재','원전','2009-12-14','12월',37876,15,2,42,9,NULL);
INSERT INTO companies VALUES('00159616','034020','두산에너빌리티','두산에너빌리티','KOSPI','산업재','원전','2000-10-25','12월',461845,16,8,24,16,NULL);
INSERT INTO companies VALUES('00161383','042700','한미반도체','한미반도체','KOSPI','IT','반도체·전자부품','2005-07-22','12월',190624,13,14,16,17,NULL);
INSERT INTO companies VALUES('00162461','009830','한화솔루션','한화솔루션','KOSPI','소재','신재생에너지','1974-06-19','12월',51568,17,9,4,27,NULL);
INSERT INTO companies VALUES('00164478','000720','현대건설','현대건설','KOSPI','산업재','건설','1984-12-22','12월',118260,16,0,113,6,NULL);
INSERT INTO companies VALUES('00164645','011200','HMM','HMM','KOSPI','산업재','운송·물류','1995-10-05','12월',204211,15,1,14,20,NULL);
INSERT INTO companies VALUES('00164742','005380','현대자동차','현대차','KOSPI','경기관련소비재','자동차·모빌리티','1974-06-28','12월',821079,13,12,0,12,NULL);
INSERT INTO companies VALUES('00164779','000660','SK하이닉스','SK하이닉스','KOSPI','IT','반도체·전자부품','1996-12-26','12월',12536435,13,19,4,14,NULL);
INSERT INTO companies VALUES('00164788','012330','현대모비스','현대모비스','KOSPI','경기관련소비재','자동차·모빌리티','1989-09-05','12월',437331,14,11,0,9,NULL);
INSERT INTO companies VALUES('00190321','030200','케이티','KT','KOSPI','커뮤니케이션서비스','통신','1998-12-23','12월',136344,14,14,1,26,NULL);
INSERT INTO companies VALUES('00231044','032820','우리기술','우리기술','KOSDAQ','산업재','원전','2000-06-22','12월',17195,13,9,18,7,NULL);
INSERT INTO companies VALUES('00231363','032640','LG유플러스','LG유플러스','KOSPI','커뮤니케이션서비스','통신','2008-04-21','12월',62561,14,2,1,7,NULL);
INSERT INTO companies VALUES('00258689','035900','JYP Ent','JYP Ent','KOSDAQ','커뮤니케이션서비스','엔터테인먼트','2001-08-30','12월',15936,13,3,1,9,'raw/ 폴더명 ''JYP Ent''(끝 마침표 제거, Windows 제약)');
INSERT INTO companies VALUES('00258801','035720','카카오','카카오','KOSPI','커뮤니케이션서비스','AI소프트웨어·플랫폼','2017-07-10','12월',160359,24,33,0,7,NULL);
INSERT INTO companies VALUES('00260930','041510','에스엠','에스엠','KOSDAQ','커뮤니케이션서비스','엔터테인먼트','2000-04-27','12월',15980,16,10,0,16,NULL);
INSERT INTO companies VALUES('00261443','036570','NC','엔씨소프트','KOSPI','커뮤니케이션서비스','게임','2003-05-22','12월',49120,15,6,3,12,NULL);
INSERT INTO companies VALUES('00266961','035420','NAVER','NAVER','KOSPI','커뮤니케이션서비스','AI소프트웨어·플랫폼','2008-11-28','12월',325659,13,17,3,5,NULL);
INSERT INTO companies VALUES('00302926','064350','현대로템','현대로템','KOSPI','산업재','방산·항공우주','2013-10-30','12월',172881,14,0,70,10,NULL);
INSERT INTO companies VALUES('00309503','047810','한국항공우주','한국항공우주','KOSPI','산업재','방산·항공우주','2011-06-30','12월',154108,14,1,55,30,NULL);
INSERT INTO companies VALUES('00356370','051900','LG생활건강','LG생활건강','KOSPI','필수소비재','소비재·유통','2001-04-25','12월',37214,13,1,0,11,NULL);
INSERT INTO companies VALUES('00360595','086280','현대글로비스','현대글로비스','KOSPI','산업재','운송·물류','2005-12-26','12월',155250,15,1,9,15,NULL);
INSERT INTO companies VALUES('00362441','307950','현대오토에버','현대오토에버','KOSPI','IT','자동차·모빌리티','2019-03-28','12월',103937,14,2,4,9,NULL);
INSERT INTO companies VALUES('00382199','055550','신한지주','신한지주','KOSPI','금융','금융·보험','2001-09-10','12월',495539,14,35,0,2,NULL);
INSERT INTO companies VALUES('00413046','068270','셀트리온','셀트리온','KOSPI','건강관리','바이오·제약','2018-02-09','12월',413015,13,29,107,51,NULL);
INSERT INTO companies VALUES('00503668','079550','LIG디펜스앤에어로스페이스','LIG넥스원','KOSPI','산업재','방산·항공우주','2015-10-02','12월',167640,14,1,71,30,'구 LIG넥스원(2026-04 사명 변경)');
INSERT INTO companies VALUES('00547583','086790','하나금융지주','하나금융지주','KOSPI','금융','금융·보험','2005-12-12','12월',363263,18,32,0,22,NULL);
INSERT INTO companies VALUES('00583424','090430','아모레퍼시픽','아모레퍼시픽','KOSPI','필수소비재','소비재·유통','2006-06-29','12월',69021,13,19,1,17,NULL);
INSERT INTO companies VALUES('00613318','122870','와이지엔터테인먼트','와이지엔터테인먼트','KOSDAQ','커뮤니케이션서비스','엔터테인먼트','2011-11-23','12월',7439,15,0,1,33,NULL);
INSERT INTO companies VALUES('00635134','097950','CJ제일제당','CJ제일제당','KOSPI','필수소비재','소비재·유통','2007-09-28','12월',29220,14,0,0,7,NULL);
INSERT INTO companies VALUES('00688996','105560','KB금융','KB금융','KOSPI','금융','금융·보험','2008-10-10','12월',608289,25,25,0,9,'[기재정정]사업보고서(2025.12) 1건 원본 XML 미제공으로 PDF/HTML 대체 수집');
INSERT INTO companies VALUES('00760971','259960','크래프톤','크래프톤','KOSPI','커뮤니케이션서비스','게임','2021-08-10','12월',111884,14,12,2,43,NULL);
INSERT INTO companies VALUES('00828497','128940','한미약품','한미약품','KOSPI','건강관리','바이오·제약','2010-07-30','12월',50219,14,2,17,11,NULL);
INSERT INTO companies VALUES('00860332','138040','메리츠금융지주','메리츠금융지주','KOSPI','금융','금융·보험','2011-05-13','12월',206339,33,18,2,22,NULL);
INSERT INTO companies VALUES('00872984','139480','이마트','이마트','KOSPI','필수소비재','소비재·유통','2011-06-10','12월',22711,13,16,3,13,NULL);
INSERT INTO companies VALUES('00877059','207940','삼성바이오로직스','삼성바이오로직스','KOSPI','건강관리','바이오·제약','2016-11-10','12월',702697,15,2,97,3,NULL);
INSERT INTO companies VALUES('00970453','214450','파마리서치','파마리서치','KOSDAQ','건강관리','바이오·제약','2015-07-24','12월',37091,14,4,1,19,NULL);
INSERT INTO companies VALUES('00989619','196170','알테오젠','알테오젠','KOSDAQ','건강관리','바이오·제약','2014-12-12','12월',161027,13,1,17,5,NULL);
INSERT INTO companies VALUES('01105153','454910','두산로보틱스','두산로보틱스','KOSPI','산업재','로봇','2023-10-05','12월',41939,11,14,1,8,NULL);
INSERT INTO companies VALUES('01160363','247540','에코프로비엠','에코프로비엠','KOSDAQ','소재','2차전지','2019-03-05','12월',105950,15,9,3,79,NULL);
INSERT INTO companies VALUES('01204056','352820','하이브','하이브','KOSPI','커뮤니케이션서비스','엔터테인먼트','2020-10-15','12월',91386,18,14,1,21,NULL);
INSERT INTO companies VALUES('01205851','267260','HD현대일렉트릭','HD현대일렉트릭','KOSPI','산업재','전력기기','2017-05-10','12월',291982,14,0,26,8,NULL);
INSERT INTO companies VALUES('01261644','277810','레인보우로보틱스','레인보우로보틱스','KOSDAQ','산업재','로봇','2021-02-03','12월',81188,14,1,13,10,NULL);
INSERT INTO companies VALUES('01316245','298040','효성중공업','효성중공업','KOSPI','산업재','전력기기','2018-07-13','12월',249991,18,0,38,16,NULL);
INSERT INTO companies VALUES('01350869','316140','우리금융지주','우리금융지주','KOSPI','금융','금융·보험','2019-02-13','12월',224616,15,33,3,8,NULL);
INSERT INTO companies VALUES('01376715','347850','디앤디파마텍','디앤디파마텍','KOSDAQ','건강관리','바이오·제약','2024-05-02','12월',27319,8,4,4,16,NULL);
INSERT INTO companies VALUES('01384787','462870','시프트업','시프트업','KOSPI','커뮤니케이션서비스','게임','2024-07-11','12월',18004,7,4,0,8,NULL);
INSERT INTO companies VALUES('01390344','329180','HD현대중공업','HD현대중공업','KOSPI','산업재','조선','2021-09-17','12월',509587,13,2,61,8,NULL);
INSERT INTO companies VALUES('01412725','336260','두산퓨얼셀','두산퓨얼셀','KOSPI','산업재','신재생에너지','2019-10-18','12월',28031,13,2,83,5,NULL);
INSERT INTO companies VALUES('01515323','373220','LG에너지솔루션','LG에너지솔루션','KOSPI','산업재','2차전지','2022-01-27','12월',771030,13,0,21,6,NULL);
INSERT INTO documents VALUES('20230206800712','00877059','삼성바이오로직스','exchange','단일판매공급계약체결','[기재정정]단일판매ㆍ공급계약체결','단일판매ㆍ공급계약체결','20230206','삼성바이오로직스',1,NULL,NULL,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/exchange/삼성바이오로직스/20230206800712','20230206800712.xml',1);
INSERT INTO documents VALUES('20230206800778','00877059','삼성바이오로직스','exchange','단일판매공급계약체결','[기재정정]단일판매ㆍ공급계약체결','단일판매ㆍ공급계약체결','20230206','삼성바이오로직스',1,NULL,NULL,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/exchange/삼성바이오로직스/20230206800778','20230206800778.xml',1);
INSERT INTO documents VALUES('20230302800001','00877059','삼성바이오로직스','exchange','단일판매공급계약체결','단일판매ㆍ공급계약체결','단일판매ㆍ공급계약체결','20230302','삼성바이오로직스',0,NULL,NULL,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/exchange/삼성바이오로직스/20230302800001','20230302800001.xml',1);
INSERT INTO documents VALUES('20230306800412','00877059','삼성바이오로직스','exchange','단일판매공급계약체결','[기재정정]단일판매ㆍ공급계약체결','단일판매ㆍ공급계약체결','20230306','삼성바이오로직스',1,NULL,NULL,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/exchange/삼성바이오로직스/20230306800412','20230306800412.xml',1);
INSERT INTO documents VALUES('20230317800146','00877059','삼성바이오로직스','exchange','신규시설투자등','신규시설투자등','신규시설투자등','20230317','삼성바이오로직스',0,NULL,NULL,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/exchange/삼성바이오로직스/20230317800146','20230317800146.xml',1);
INSERT INTO documents VALUES('20230324001238','00877059','삼성바이오로직스','holding','대량보유상황보고서','주식등의대량보유상황보고서(일반)','일반','20230324','삼성물산',0,NULL,NULL,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/holding/삼성바이오로직스/20230324001238','20230324001238.xml',1);
INSERT INTO documents VALUES('20230328801361','00877059','삼성바이오로직스','exchange','투자판단관련주요경영사항','[기재정정]투자판단관련주요경영사항','투자판단관련주요경영사항','20230328','삼성바이오로직스',1,NULL,NULL,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/exchange/삼성바이오로직스/20230328801361','20230328801361.xml',1);
INSERT INTO documents VALUES('20230328801524','00877059','삼성바이오로직스','exchange','투자판단관련주요경영사항','[기재정정]투자판단관련주요경영사항','투자판단관련주요경영사항','20230328','삼성바이오로직스',1,NULL,NULL,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/exchange/삼성바이오로직스/20230328801524','20230328801524.xml',1);
INSERT INTO documents VALUES('20230426800350','00877059','삼성바이오로직스','exchange','단일판매공급계약체결','[기재정정]단일판매ㆍ공급계약체결','단일판매ㆍ공급계약체결','20230426','삼성바이오로직스',1,NULL,NULL,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/exchange/삼성바이오로직스/20230426800350','20230426800350.xml',1);
INSERT INTO documents VALUES('20230426800398','00877059','삼성바이오로직스','exchange','단일판매공급계약체결','[기재정정]단일판매ㆍ공급계약체결','단일판매ㆍ공급계약체결','20230426','삼성바이오로직스',1,NULL,NULL,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/exchange/삼성바이오로직스/20230426800398','20230426800398.xml',1);
INSERT INTO documents VALUES('20230515002481','00877059','삼성바이오로직스','periodic','quarter','분기보고서 (2023.03)','2023.03','20230515','삼성바이오로직스',0,2023,3,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/periodic/삼성바이오로직스/20230515002481_quarter_2023_03','20230515002481.xml',1);
INSERT INTO documents VALUES('20230530800310','00877059','삼성바이오로직스','exchange','투자판단관련주요경영사항','투자판단관련주요경영사항','투자판단관련주요경영사항','20230530','삼성바이오로직스',0,NULL,NULL,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/exchange/삼성바이오로직스/20230530800310','20230530800310.xml',1);
INSERT INTO documents VALUES('20230605800001','00877059','삼성바이오로직스','exchange','투자판단관련주요경영사항','투자판단관련주요경영사항','투자판단관련주요경영사항','20230605','삼성바이오로직스',0,NULL,NULL,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/exchange/삼성바이오로직스/20230605800001','20230605800001.xml',1);
INSERT INTO documents VALUES('20230605800006','00877059','삼성바이오로직스','exchange','단일판매공급계약체결','[기재정정]단일판매ㆍ공급계약체결','단일판매ㆍ공급계약체결','20230605','삼성바이오로직스',1,NULL,NULL,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/exchange/삼성바이오로직스/20230605800006','20230605800006.xml',1);
INSERT INTO documents VALUES('20230605800274','00877059','삼성바이오로직스','exchange','신규시설투자등','[기재정정]신규시설투자등','신규시설투자등','20230605','삼성바이오로직스',1,NULL,NULL,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/exchange/삼성바이오로직스/20230605800274','20230605800274.xml',1);
INSERT INTO documents VALUES('20230608800001','00877059','삼성바이오로직스','exchange','투자판단관련주요경영사항','투자판단관련주요경영사항','투자판단관련주요경영사항','20230608','삼성바이오로직스',0,NULL,NULL,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/exchange/삼성바이오로직스/20230608800001','20230608800001.xml',1);
INSERT INTO documents VALUES('20230629800664','00877059','삼성바이오로직스','exchange','투자판단관련주요경영사항','[기재정정]투자판단관련주요경영사항','투자판단관련주요경영사항','20230629','삼성바이오로직스',1,NULL,NULL,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/exchange/삼성바이오로직스/20230629800664','20230629800664.xml',1);
INSERT INTO documents VALUES('20230629800701','00877059','삼성바이오로직스','exchange','투자판단관련주요경영사항','[기재정정]투자판단관련주요경영사항','투자판단관련주요경영사항','20230629','삼성바이오로직스',1,NULL,NULL,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/exchange/삼성바이오로직스/20230629800701','20230629800701.xml',1);
INSERT INTO documents VALUES('20230704800001','00877059','삼성바이오로직스','exchange','단일판매공급계약체결','[기재정정]단일판매ㆍ공급계약체결','단일판매ㆍ공급계약체결','20230704','삼성바이오로직스',1,NULL,NULL,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/exchange/삼성바이오로직스/20230704800001','20230704800001.xml',1);
INSERT INTO documents VALUES('20230704800004','00877059','삼성바이오로직스','exchange','단일판매공급계약체결','단일판매ㆍ공급계약체결','단일판매ㆍ공급계약체결','20230704','삼성바이오로직스',0,NULL,NULL,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/exchange/삼성바이오로직스/20230704800004','20230704800004.xml',1);
INSERT INTO documents VALUES('20230710800001','00877059','삼성바이오로직스','exchange','단일판매공급계약체결','단일판매ㆍ공급계약체결','단일판매ㆍ공급계약체결','20230710','삼성바이오로직스',0,NULL,NULL,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/exchange/삼성바이오로직스/20230710800001','20230710800001.xml',1);
INSERT INTO documents VALUES('20230731800350','00877059','삼성바이오로직스','exchange','단일판매공급계약체결','[기재정정]단일판매ㆍ공급계약체결','단일판매ㆍ공급계약체결','20230731','삼성바이오로직스',1,NULL,NULL,'/Users/imdonghyeon/mirae_ai_hackathon/raw_data/raw/exchange/삼성바이오로직스/20230731800350','20230731800350.xml',1);
INSERT INTO exchange_fields VALUES('20230206800712',NULL,1,'정정일자','2023-02-06',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230206800712','1',2,'1. 정정관련 공시서류','단일판매·공급계약 체결',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230206800712','2',3,'2. 정정관련 공시서류제출일','2020-08-05',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230206800712','3',4,'3. 정정사유','고객사의 요청에 따른 계약금액 변경',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230206800712','4',7,'정정항목','2. 계약내역
- 계약금액(원)',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230206800712','4',7,'정정전','270,765,248,908',270765248908.0,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230206800712','4',7,'정정후','257,732,228,908',257732228908.0,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230206800712','4',8,'정정항목','2. 계약내역
- 매출액대비(%)',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230206800712','4',8,'정정전','38.59',38.59,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230206800712','4',8,'정정후','36.74',36.74,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230206800712','4',9,'정정항목','2. 계약기간
- 종료일',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230206800712','4',9,'정정전','2023-12-31',NULL,'date','matrix');
INSERT INTO exchange_fields VALUES('20230206800712','4',9,'정정후','2024-12-31',NULL,'date','matrix');
INSERT INTO exchange_fields VALUES('20230206800712','4',10,'정정항목','9. 기타 투자판단과 관련한
중요사항',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230206800712','4',10,'정정전','- 상기 계약금액은 직전 공시
금액 USD 194,646,568에서
고객사의 요청으로
USD 32,220,000 증가한
확정금액 USD 226,866,568
에, 최초공시시점인 2020년
8월 5일 최초 매매기준율
(1,193.50 KRW/USD)을
적용한 금액임',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230206800712','4',10,'정정후','- 상기 계약금액은 직전 공시
금액 USD 226,866,568에서
고객사의 요청으로
USD 10,920,000 감소한
확정금액 USD 215,946,568
에, 최초공시시점인 2020년
8월 5일 최초 매매기준율
(1,193.50 KRW/USD)을
적용한 금액임

- 금번 변동된 계약금액
USD 10,920,000은 고객사
와의 다른 계약금액 증가로
대체됨',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230206800712',NULL,11,'정정신고(보고)','-',NULL,'na','fullwidth');
INSERT INTO exchange_fields VALUES('20230206800712','1',12,'1. 판매ㆍ공급계약 구분','기타 판매ㆍ공급계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230206800712','1',13,'- 체결계약명','의약품 위탁생산계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230206800712','2',14,'계약금액(원)','257,732,228,908',257732228908.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230206800712','2',15,'최근매출액(원)','701,591,859,755',701591859755.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230206800712','2',16,'매출액대비(%)','36.74',36.74,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230206800712','2',17,'대규모법인여부','해당',NULL,'text','rowspan');
INSERT INTO exchange_fields VALUES('20230206800712','3',18,'3. 계약상대','GlaxoSmithKline Trading Services Limited',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230206800712','3',19,'- 회사와의 관계','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230206800712','4',20,'4. 판매ㆍ공급지역','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230206800712','5',21,'시작일','2020-04-09',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230206800712','5',22,'종료일','2024-12-31',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230206800712','6',23,'6. 주요 계약조건','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230206800712','7',24,'7. 계약(수주)일자','2022-03-15',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230206800712','8',25,'유보사유','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230206800712','8',26,'유보기한','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230206800712','9',28,'9. 기타 투자판단과 관련한 중요사항','- 해당 계약은 2020년 8월 5일에 정정공시된 ''투자판단 관련 주요경영사항''에 대한

본계약 체결건임

- 상기 계약금액은 직전 공시금액 USD 226,866,568에서 고객사의 요청으로

USD 10,920,000 감소한 확정금액 USD 215,946,568에, 최초공시시점인 2020년 8월 5일

최초 매매기준율(1,193.50 KRW/USD)을 적용한 금액임

- 금번 변동된 계약금액 USD 10,920,000은 고객사와의 다른 계약금액 증가로 대체됨

- 상기 계약기간 종료일은 생산일정 등 계약조건 변경에 따라 변동 가능함',NULL,'text','fullwidth');
INSERT INTO exchange_fields VALUES('20230206800712',NULL,29,'※ 관련공시','2020-04-10 투자판단 관련 주요경영사항
2020-04-10 투자판단 관련 주요경영사항
2020-08-05 투자판단 관련 주요경영사항
2020-08-05 단일판매ㆍ공급계약체결
2021-11-22 단일판매ㆍ공급계약체결
2022-02-08 단일판매ㆍ공급계약체결
2022-03-15 단일판매ㆍ공급계약체결',NULL,'text','link');
INSERT INTO exchange_fields VALUES('20230206800778',NULL,1,'정정일자','2023-02-06',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230206800778','1',2,'1. 정정관련 공시서류','단일판매·공급계약 체결',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230206800778','2',3,'2. 정정관련 공시서류제출일','2020-05-22',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230206800778','3',4,'3. 정정사유','고객사의 요청에 따른 계약금액 변경',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230206800778','4',7,'정정항목','2. 계약내역
- 계약금액(원)',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230206800778','4',7,'정정전','620,495,895,075',620495895075.0,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230206800778','4',7,'정정후','666,685,731,075',666685731075.0,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230206800778','4',8,'정정항목','2. 계약내역
- 매출액대비(%)',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230206800778','4',8,'정정전','88.44',88.44,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230206800778','4',8,'정정후','95.02',95.02,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230206800778','4',9,'정정항목','9. 기타 투자판단과 관련한
중요사항',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230206800778','4',9,'정정전','- 상기 계약금액은 직전 공시
금액 USD 414,352,125에서
고객사 요청으로
USD 91,020,000이 증가한
확정금액 USD 505,372,125
에, 최초공시시점인 2020년
5월 21일 최초 매매기준율
(1,227.80원/$)을 적용한
금액임',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230206800778','4',9,'정정후','- 상기 계약금액은 직전 공시
금액 USD 505,372,125에서
고객사 요청으로
USD 37,620,000이 증가한
확정금액 USD 542,992,125
에, 최초공시시점인 2020년
5월 21일 최초 매매기준율
(1,227.80원/$)을 적용한
금액임',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230206800778',NULL,10,'정정신고(보고)','-',NULL,'na','fullwidth');
INSERT INTO exchange_fields VALUES('20230206800778','1',11,'1. 판매ㆍ공급계약 구분','기타 판매ㆍ공급계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230206800778','1',12,'- 체결계약명','의약품 위탁생산계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230206800778','2',13,'계약금액(원)','666,685,731,075',666685731075.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230206800778','2',14,'최근매출액(원)','701,591,859,755',701591859755.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230206800778','2',15,'매출액대비(%)','95.02',95.02,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230206800778','2',16,'대규모법인여부','해당',NULL,'text','rowspan');
INSERT INTO exchange_fields VALUES('20230206800778','3',17,'3. 계약상대','GlaxoSmithKline Trading Services Limited',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230206800778','3',18,'- 회사와의 관계','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230206800778','4',19,'4. 판매ㆍ공급지역','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230206800778','5',20,'시작일','2020-05-21',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230206800778','5',21,'종료일','2028-12-31',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230206800778','6',22,'6. 주요 계약조건','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230206800778','7',23,'7. 계약(수주)일자','2022-02-08',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230206800778','8',24,'유보사유','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230206800778','8',25,'유보기한','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230206800778','9',27,'9. 기타 투자판단과 관련한 중요사항','- 해당 계약은 2020년 4월 22일에 공시한 ''투자판단 관련 주요경영사항''에 대한

본계약 체결건임

- 상기 계약금액은 직전 공시금액 USD 505,372,125에서 고객사 요청으로 USD 37,620,000이

증가한 확정금액 USD 542,992,125에, 최초공시시점인 2020년 5월 21일 최초 매매기준율

(1,227.80원/$)을 적용한 금액임

- 고객사 수요 증가시 협의 후 확정 계약금액이 추가로 증가할 수 있음',NULL,'text','fullwidth');
INSERT INTO exchange_fields VALUES('20230206800778',NULL,28,'※ 관련공시','2020-04-22 투자판단 관련 주요경영사항
2020-05-22 단일판매ㆍ공급계약체결
2020-12-22 단일판매ㆍ공급계약체결
2021-11-22 단일판매ㆍ공급계약체결
2021-11-22 단일판매ㆍ공급계약체결
2022-02-08 단일판매ㆍ공급계약체결
2023-02-06 단일판매ㆍ공급계약체결',NULL,'text','link');
INSERT INTO exchange_fields VALUES('20230302800001','1',1,'1. 판매ㆍ공급계약 구분','기타 판매ㆍ공급계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230302800001','1',2,'- 체결계약명','의약품 위탁생산계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230302800001','2',3,'계약금액(원)','240,993,039,040',240993039040.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230302800001','2',4,'최근매출액(원)','1,568,006,928,039',1568006928039.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230302800001','2',5,'매출액대비(%)','15.37',15.37,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230302800001','2',6,'대규모법인여부','해당',NULL,'text','rowspan');
INSERT INTO exchange_fields VALUES('20230302800001','3',7,'3. 계약상대','Pfizer Ireland Pharmaceuticals',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230302800001','3',8,'- 회사와의 관계','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230302800001','4',9,'4. 판매ㆍ공급지역','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230302800001','5',10,'시작일','2023-02-20',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230302800001','5',11,'종료일','2029-12-31',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230302800001','6',12,'6. 주요 계약조건','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230302800001','7',13,'7. 계약(수주)일자','2023-02-28',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230302800001','8',14,'유보사유','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230302800001','8',15,'유보기한','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230302800001','9',17,'9. 기타 투자판단과 관련한 중요사항','- 상기 계약금액은 확정 계약금액(USD 182,681,200)에, 2023년 3월 2일 최초 매매기준율

(USD/KRW 1,319.20)을 적용한 금액임

- 상기 최근매출액은 2021년 연결재무제표 기준임

- 상기 계약기간 종료일은 생산일정 등 계약조건 변경에 따라 변동 가능함',NULL,'text','fullwidth');
INSERT INTO exchange_fields VALUES('20230302800001',NULL,18,'※ 관련공시','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230306800412',NULL,1,'정정일자','2023-03-06',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230306800412','1',2,'1. 정정관련 공시서류','단일판매·공급계약 체결',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230306800412','2',3,'2. 정정관련 공시서류제출일','2022-03-28',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230306800412','3',4,'3. 정정사유','고객사의 요청에 따른 계약금액 변경',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230306800412','4',7,'정정항목','2. 계약내역
- 계약금액(원)',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230306800412','4',7,'정정전','112,133,915,790',112133915790.0,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230306800412','4',7,'정정후','327,826,300,620',327826300620.0,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230306800412','4',8,'정정항목','2. 계약내역
- 매출액대비(%)',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230306800412','4',8,'정정전','9.63',9.63,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230306800412','4',8,'정정후','28.14',28.14,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230306800412','4',9,'정정항목','9. 기타 투자판단과 관련한 중요사항',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230306800412','4',9,'정정전','- 해당 계약은 2019년 12월
20일에 최초 체결되었으며,
고객사의 수요증가로 확정
매출액이 USD 92,041,300
으로 증가한 건임. 상기
계약금액은 2022년 3월 28일
최초 매매기준율
(USD/KRW 1,219.40)을
적용한 금액임

- 향후 고객사와의 추가 협의
등을 통해 확정 계약금액은
USD 177,454,600으로 증가할
수 있음',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230306800412','4',9,'정정후','- 해당 계약은 2019년 12월
20일에 최초 체결되었으며,
상기 계약금액은 직전 공시
금액 USD 92,041,300에서
고객사의 요청으로
USD 176,801,000 증가한
확정 금액 USD 268,842,300
에, 최초공시시점인 2022년
3월 28일 최초 매매기준율
(USD/KRW 1,219.40)을
적용한 금액임',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230306800412',NULL,10,'정정신고(보고)','-',NULL,'na','fullwidth');
INSERT INTO exchange_fields VALUES('20230306800412','1',11,'1. 판매ㆍ공급계약 구분','기타 판매ㆍ공급계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230306800412','1',12,'- 체결계약명','의약품 위탁생산계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230306800412','2',13,'계약금액(원)','327,826,300,620',327826300620.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230306800412','2',14,'최근매출액(원)','1,164,776,873,641',1164776873641.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230306800412','2',15,'매출액대비(%)','28.14',28.14,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230306800412','2',16,'대규모법인여부','해당',NULL,'text','rowspan');
INSERT INTO exchange_fields VALUES('20230306800412','3',17,'3. 계약상대','Eli Lilly Kinsale Limited',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230306800412','3',18,'- 회사와의 관계','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230306800412','4',19,'4. 판매ㆍ공급지역','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230306800412','5',20,'시작일','2019-12-20',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230306800412','5',21,'종료일','2029-12-31',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230306800412','6',22,'6. 주요 계약조건','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230306800412','7',23,'7. 계약(수주)일자','2022-03-28',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230306800412','8',24,'유보사유','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230306800412','8',25,'유보기한','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230306800412','9',27,'9. 기타 투자판단과 관련한 중요사항','- 해당 계약은 2019년 12월 20일에 최초 체결되었으며, 상기 계약금액은 직전 공시금액

USD 92,041,300에서 고객사의 요청으로 USD 176,801,000 증가한 확정 금액

USD 268,842,300에, 최초공시시점인 2022년 3월 28일 최초 매매기준율

(USD/KRW 1,219.40)을 적용한 금액임

- 상기 최근매출액은 2020년 연결재무제표 기준임

- 상기 계약기간 종료일은 생산일정 등 계약조건 변경에 따라 변동 가능함',NULL,'text','fullwidth');
INSERT INTO exchange_fields VALUES('20230306800412',NULL,28,'※ 관련공시','2022-03-28 단일판매ㆍ공급계약체결',NULL,'text','link');
INSERT INTO exchange_fields VALUES('20230317800146','1',1,'1. 투자구분','별도공장의 신설',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230317800146','1',2,'- 투자대상','송도 제2바이오캠퍼스 내 5공장 신설',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230317800146','2',3,'투자금액(원)','1,980,100,000,000',1980100000000.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230317800146','2',4,'자기자본(원)','8,995,284,255,250',8995284255250.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230317800146','2',5,'자기자본대비(%)','22.01',22.01,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230317800146','2',6,'대규모법인여부','해당',NULL,'text','rowspan');
INSERT INTO exchange_fields VALUES('20230317800146','3',7,'3. 투자목적','바이오의약품 생산 시설 확대를 통한 경쟁력 강화',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230317800146','4',8,'시작일','2023-03-17',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230317800146','4',9,'종료일','2025-09-30',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230317800146','5',10,'5. 이사회결의일(결정일)','2023-03-17',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230317800146','5',11,'참석(명)','4',4.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230317800146','5',12,'불참(명)','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230317800146','5',13,'- 감사(사외이사가 아닌 감사위원) 참석여부','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230317800146','6',14,'유보사유','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230317800146','6',15,'유보기한','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230317800146','7',16,'7. 기타 투자판단과 관련한 중요사항','- 당사 5공장은 180,000L 규모로 건설될 예정임

- 상기 ''2. 투자내역''의 자기자본은 2021년말

연결재무제표 자기자본에, 2022년 자본금 및

자본 잉여금의 증감을 반영함

- 상기 ''4. 투자기간''의 시작일은 이사회 결의일

기준이며, 종료일은 향후 투자 집행과정에서

경영환경의 변화 및 내부 진행일정에 따라

변동될 수 있음

- 본 투자건과 관련된 세부적인 사항의 결정 및

구체적인 실행에 관한 일체의 권한은

대표이사에게 위임함',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230317800146',NULL,17,'※ 관련공시','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230328801361',NULL,1,'정정일자','2023-03-28',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230328801361','1',2,'1. 정정관련 공시서류','투자판단 관련 주요경영사항',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230328801361','2',3,'2. 정정관련 공시서류제출일','2021-12-23',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230328801361','3',4,'3. 정정사유','고객사와의 협의에 따른 계약기간 및 유보일자 변경',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230328801361','4',7,'정정항목','2. 주요내용
4) 계약기간',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230328801361','4',7,'정정전','2021.10.30 ~ 2023.03.31',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230328801361','4',7,'정정후','2021.10.30 ~ 2023.06.30',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230328801361','4',8,'정정항목','4. 기타 투자판단과 관련한
중요사항',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230328801361','4',8,'정정전','- 계약상대는 경영상 비밀
유지사유로 2023년 3월
31일 이전 공개될 예정
이며, 해당 일자는 추후
변동 가능함',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230328801361','4',8,'정정후','- 계약상대는 경영상 비밀
유지사유로 2023년 6월
30일 이전 공개될 예정
이며, 해당 일자는 추후
변동 가능함',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230328801361','4',9,'정정항목','【공시유보 관련사항】
3. 유보기한',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230328801361','4',9,'정정전','2023-03-31',NULL,'date','matrix');
INSERT INTO exchange_fields VALUES('20230328801361','4',9,'정정후','2023-06-30',NULL,'date','matrix');
INSERT INTO exchange_fields VALUES('20230328801361',NULL,10,'정정신고(보고)','-',NULL,'na','fullwidth');
INSERT INTO exchange_fields VALUES('20230328801361','1',11,'1. 제목','바이오의약품 위탁생산계약 의향서 체결',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230328801361','2',12,'2. 주요내용','1) 계약 상대방 : 유럽 소재 제약사

2) 계약 금액 : 91,369,732,137원

3) 의향서 체결일자 : 2021.10.30

4) 계약기간 : 2021.10.30 ~ 2023.06.30',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230328801361','3',13,'3. 이사회결의일(결정일) 또는 사실확인일','2022-03-30',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230328801361','3',14,'참석(명)','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230328801361','3',15,'불참(명)','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230328801361','3',16,'- 감사(사외이사가 아닌 감사위원) 참석여부','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230328801361','4',18,'4. 기타 투자판단과 관련한 중요사항','- 당사는 2021년 10월 30일 위탁생산계약 의향서를 체결하였고, 2021년 12월 23일

계약상 특정조건이 충족함에 따라 공시를 진행함

- 상기 계약금액은 직전 공시금액 USD 56,581,000에서 고객사의 요청으로 USD 20,122,939

증가한 확정 금액 USD 76,703,939에 2021년 12월 23일 최초 매매기준율

(USD/KRW 1,191.20)을 적용한 금액임

- 상기 계약 금액은 당사의 최근사업연도 매출액(1,164,776,873,641원)의 7.84%에

해당하는 금액임

- 상기 계약 금액은 양사간 계약상 구속력이 있으며, 향후 본계약을 체결할 경우

확정된 내용을 공시할 예정임

- 계약상대는 경영상 비밀유지 사유로 2023년 6월 30일 이전 공개될 예정이며,

해당 일자는 추후 변동 가능함',NULL,'text','fullwidth');
INSERT INTO exchange_fields VALUES('20230328801361',NULL,19,'※ 관련공시','2021-12-23 투자판단 관련 주요경영사항
2022-03-31 투자판단 관련 주요경영사항
2022-06-30 투자판단 관련 주요경영사항
2022-09-13 투자판단 관련 주요경영사항
2022-12-28 투자판단 관련 주요경영사항',NULL,'text','link');
INSERT INTO exchange_fields VALUES('20230328801361','1',20,'1. 유보사항','계약 상대방',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230328801361','2',21,'2. 유보사유','경영상 비밀유지',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230328801361','3',22,'3. 유보기한','2023-06-30',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230328801524',NULL,1,'정정일자','2023-03-28',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230328801524','1',2,'1. 정정관련 공시서류','투자판단 관련 주요경영사항',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230328801524','2',3,'2. 정정관련 공시서류제출일','2022-04-25',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230328801524','3',4,'3. 정정사유','고객사와의 협의에 따른 계약기간 및 유보일자 변경',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230328801524','4',7,'정정항목','2. 주요내용
4) 계약기간',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230328801524','4',7,'정정전','2022.04.25 ~ 2023.03.31',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230328801524','4',7,'정정후','2022.04.25 ~ 2023.06.30',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230328801524','4',8,'정정항목','4. 기타 투자판단과 관련한
중요사항',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230328801524','4',8,'정정전','- 계약상대는 경영상 비밀
유지사유로 2023년 3월
31일 이전 공개될 예정
이며, 해당일자는 추후
변동 가능함',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230328801524','4',8,'정정후','- 계약상대는 경영상 비밀
유지사유로 2023년 6월
30일 이전 공개될 예정
이며, 해당일자는 추후
변동 가능함',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230328801524','4',9,'정정항목','【공시유보 관련사항】
3. 유보기한',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230328801524','4',9,'정정전','2023-03-31',NULL,'date','matrix');
INSERT INTO exchange_fields VALUES('20230328801524','4',9,'정정후','2023-06-30',NULL,'date','matrix');
INSERT INTO exchange_fields VALUES('20230328801524',NULL,10,'정정신고(보고)','-',NULL,'na','fullwidth');
INSERT INTO exchange_fields VALUES('20230328801524','1',11,'1. 제목','바이오의약품 위탁생산계약 의향서 체결',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230328801524','2',12,'2. 주요내용','1) 계약 상대방 : 유럽 소재 제약사

2) 계약 금액 : 154,093,728,300원

3) 의향서 체결일자 : 2022.04.25

4) 계약기간 : 2022.04.25 ~ 2023.06.30',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230328801524','3',13,'3. 이사회결의일(결정일) 또는 사실확인일','2022-04-25',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230328801524','3',14,'참석(명)','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230328801524','3',15,'불참(명)','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230328801524','3',16,'- 감사(사외이사가 아닌 감사위원) 참석여부','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230328801524','4',18,'4. 기타 투자판단과 관련한 중요사항','- 상기 계약 금액은 확정 계약금액 USD 124,099,000에 2022년 4월 25일 최초매매기준율

(USD/KRW 1,241.70)을 적용한 금액이며, 당사의 최근사업연도 매출액

(1,568,006,928,039원)의 9.38%에 해당하는 금액임

- 상기 계약 금액은 양사간 계약상 구속력이 있으며, 향후 본계약을 체결할 경우

확정된 내용을 공시할 예정임

- 계약상대는 경영상 비밀유지 사유로 2023년 6월 30일 이전 공개될 예정이며,

해당 일자는 추후 변동 가능함',NULL,'text','fullwidth');
INSERT INTO exchange_fields VALUES('20230328801524',NULL,19,'※ 관련공시','2022-04-25 투자판단 관련 주요경영사항
2022-08-31 투자판단 관련 주요경영사항
2022-12-28 투자판단 관련 주요경영사항',NULL,'text','link');
INSERT INTO exchange_fields VALUES('20230328801524','1',20,'1. 유보사항','계약 상대방',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230328801524','2',21,'2. 유보사유','경영상 비밀유지',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230328801524','3',22,'3. 유보기한','2023-06-30',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230426800350',NULL,1,'정정일자','2023-04-26',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230426800350','1',2,'1. 정정관련 공시서류','단일판매·공급계약 체결',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230426800350','2',3,'2. 정정관련 공시서류제출일','2020-08-05',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230426800350','3',4,'3. 정정사유','고객사의 요청에 따른 계약금액 변경',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230426800350','4',7,'정정항목','2. 계약내역
- 계약금액(원)',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230426800350','4',7,'정정전','257,732,228,908',257732228908.0,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230426800350','4',7,'정정후','219,492,488,908',219492488908.0,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230426800350','4',8,'정정항목','2. 계약내역
- 매출액대비(%)',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230426800350','4',8,'정정전','36.74',36.74,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230426800350','4',8,'정정후','31.28',31.28,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230426800350','4',9,'정정항목','9. 기타 투자판단과 관련한
중요사항',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230426800350','4',9,'정정전','- 상기 계약금액은 직전 공시
금액 USD 226,866,568에서
고객사의 요청으로
USD 10,920,000 감소한 확정
금액 USD 215,946,568에,
최초공시시점인 2020년 8월
5일 최초 매매기준율
(1,193.50 KRW/USD)을
적용한 금액임

- 금번 변동된 계약금액
USD 10,920,000은
고객사와의 다른 계약금액
증가로 대체됨',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230426800350','4',9,'정정후','- 상기 계약금액은 직전 공시
금액 USD 215,946,568에서
고객사의 요청으로
USD 32,040,000 감소한 확정
금액 USD 183,906,568에,
최초공시시점인 2020년 8월
5일 최초 매매기준율
(1,193.50 KRW/USD)을
적용한 금액임

- 금번 변동된 계약금액
USD 32,040,000은
고객사와의 다른 계약금액
증가로 대체됨',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230426800350',NULL,10,'정정신고(보고)','-',NULL,'na','fullwidth');
INSERT INTO exchange_fields VALUES('20230426800350','1',11,'1. 판매ㆍ공급계약 구분','기타 판매ㆍ공급계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230426800350','1',12,'- 체결계약명','의약품 위탁생산계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230426800350','2',13,'계약금액(원)','219,492,488,908',219492488908.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230426800350','2',14,'최근매출액(원)','701,591,859,755',701591859755.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230426800350','2',15,'매출액대비(%)','31.28',31.28,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230426800350','2',16,'대규모법인여부','해당',NULL,'text','rowspan');
INSERT INTO exchange_fields VALUES('20230426800350','3',17,'3. 계약상대','GlaxoSmithKline Trading Services Limited',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230426800350','3',18,'- 회사와의 관계','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230426800350','4',19,'4. 판매ㆍ공급지역','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230426800350','5',20,'시작일','2020-04-09',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230426800350','5',21,'종료일','2024-12-31',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230426800350','6',22,'6. 주요 계약조건','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230426800350','7',23,'7. 계약(수주)일자','2022-03-15',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230426800350','8',24,'유보사유','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230426800350','8',25,'유보기한','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230426800350','9',27,'9. 기타 투자판단과 관련한 중요사항','- 해당 계약은 2020년 8월 5일에 정정공시된 ''투자판단 관련 주요경영사항''에 대한

본계약 체결건임

- 상기 계약금액은 직전 공시금액 USD 215,946,568에서 고객사의 요청으로

USD 32,040,000 감소한 확정 금액 USD 183,906,568에, 최초공시시점인 2020년 8월 5일

최초 매매기준율(1,193.50 KRW/USD)을 적용한 금액임

- 금번 변동된 계약금액 USD 32,040,000은 고객사와의 다른 계약금액 증가로 대체됨

- 상기 계약기간 종료일은 생산일정 등 계약조건 변경에 따라 변동 가능함',NULL,'text','fullwidth');
INSERT INTO exchange_fields VALUES('20230426800350',NULL,28,'※ 관련공시','2020-04-10 투자판단 관련 주요경영사항
2020-04-10 투자판단 관련 주요경영사항
2020-08-05 투자판단 관련 주요경영사항
2020-08-05 단일판매ㆍ공급계약체결
2021-11-22 단일판매ㆍ공급계약체결
2022-02-08 단일판매ㆍ공급계약체결
2022-03-15 단일판매ㆍ공급계약체결
2023-02-06 단일판매ㆍ공급계약체결',NULL,'text','link');
INSERT INTO exchange_fields VALUES('20230426800398',NULL,1,'정정일자','2023-04-26',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230426800398','1',2,'1. 정정관련 공시서류','단일판매·공급계약 체결',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230426800398','2',3,'2. 정정관련 공시서류제출일','2020-05-22',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230426800398','3',4,'3. 정정사유','고객사의 요청에 따른 계약금액 변경',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230426800398','4',7,'정정항목','2. 계약내역
- 계약금액(원)',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230426800398','4',7,'정정전','666,685,731,075',666685731075.0,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230426800398','4',7,'정정후','706,024,443,075',706024443075.0,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230426800398','4',8,'정정항목','2. 계약내역
- 매출액대비(%)',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230426800398','4',8,'정정전','95.02',95.02,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230426800398','4',8,'정정후','100.63',100.63,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230426800398','4',9,'정정항목','9. 기타 투자판단과 관련한
중요사항',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230426800398','4',9,'정정전','- 상기 계약금액은 직전 공시
금액 USD 505,372,125에서
고객사 요청으로
USD 37,620,000이 증가한
확정금액 USD 542,992,125
에, 최초공시시점인 2020년
5월 21일 최초 매매기준율
(1,227.80원/$)을 적용한
금액임',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230426800398','4',9,'정정후','- 상기 계약금액은 직전 공시
금액 USD 542,992,125에서
고객사 요청으로
USD 32,040,000이 증가한
확정금액 USD 575,032,125
에, 최초공시시점인 2020년
5월 21일 최초 매매기준율
(1,227.80원/$)을 적용한
금액임',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230426800398',NULL,10,'정정신고(보고)','-',NULL,'na','fullwidth');
INSERT INTO exchange_fields VALUES('20230426800398','1',11,'1. 판매ㆍ공급계약 구분','기타 판매ㆍ공급계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230426800398','1',12,'- 체결계약명','의약품 위탁생산계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230426800398','2',13,'계약금액(원)','706,024,443,075',706024443075.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230426800398','2',14,'최근매출액(원)','701,591,859,755',701591859755.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230426800398','2',15,'매출액대비(%)','100.63',100.63,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230426800398','2',16,'대규모법인여부','해당',NULL,'text','rowspan');
INSERT INTO exchange_fields VALUES('20230426800398','3',17,'3. 계약상대','GlaxoSmithKline Trading Services Limited',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230426800398','3',18,'- 회사와의 관계','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230426800398','4',19,'4. 판매ㆍ공급지역','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230426800398','5',20,'시작일','2020-05-21',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230426800398','5',21,'종료일','2028-12-31',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230426800398','6',22,'6. 주요 계약조건','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230426800398','7',23,'7. 계약(수주)일자','2022-02-08',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230426800398','8',24,'유보사유','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230426800398','8',25,'유보기한','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230426800398','9',27,'9. 기타 투자판단과 관련한 중요사항','- 해당 계약은 2020년 4월 22일에 공시한 ''투자판단 관련 주요경영사항''에 대한

본계약 체결건임

- 상기 계약금액은 직전 공시금액 USD 542,992,125에서 고객사 요청으로 USD 32,040,000이

증가한 확정금액 USD 575,032,125에, 최초공시시점인 2020년 5월 21일 최초 매매기준율

(1,227.80원/$)을 적용한 금액임

- 고객사 수요 증가시 협의 후 확정 계약금액이 추가로 증가할 수 있음',NULL,'text','fullwidth');
INSERT INTO exchange_fields VALUES('20230426800398',NULL,28,'※ 관련공시','2020-04-22 투자판단 관련 주요경영사항
2020-05-22 단일판매ㆍ공급계약체결
2020-12-22 단일판매ㆍ공급계약체결
2021-11-22 단일판매ㆍ공급계약체결
2021-11-22 단일판매ㆍ공급계약체결
2022-02-08 단일판매ㆍ공급계약체결
2023-02-06 단일판매ㆍ공급계약체결
2023-02-06 단일판매ㆍ공급계약체결
2023-04-26 단일판매ㆍ공급계약체결',NULL,'text','link');
INSERT INTO exchange_fields VALUES('20230530800310','1',1,'1. 제목','바이오의약품 위탁생산계약 의향서 체결',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230530800310','2',2,'2. 주요내용','1) 계약 상대방 : 유럽 소재 제약사

2) 계약 금액 : 107,513,583,360원

3) 의향서 체결일자 : 2023.05.30',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230530800310','3',3,'3. 이사회결의일(결정일) 또는 사실확인일','2023-05-30',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230530800310','3',4,'참석(명)','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230530800310','3',5,'불참(명)','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230530800310','3',6,'- 감사(사외이사가 아닌 감사위원) 참석여부','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230530800310','4',8,'4. 기타 투자판단과 관련한 중요사항','- 상기 계약 금액은 확정된 계약금액 USD 81,105,600에 2023년 5월 30일 최초매매기준율

(USD/KRW 1,325.60)을 적용한 금액임

- 상기 계약 금액은 당사의 최근사업연도 매출액(3,001,295,197,683원)의 3.58%에

해당하는 금액임

- 상기 계약 금액은 양사간 계약상 구속력이 있으며, 향후 본계약을 체결할 경우

확정된 내용을 공시할 예정임

- 계약 기간은 의향서 체결일부터 본계약 체결일까지임

- 계약상대는 경영상 비밀유지 사유로 본계약 체결시 공시 예정임',NULL,'text','fullwidth');
INSERT INTO exchange_fields VALUES('20230530800310',NULL,9,'※ 관련공시','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230530800310','1',10,'1. 유보사항','계약 상대방',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230530800310','2',11,'2. 유보사유','경영상 비밀유지',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230530800310','3',12,'3. 유보기한','2023-12-31',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230605800001','1',1,'1. 제목','바이오의약품 위탁생산계약 의향서 체결',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230605800001','2',2,'2. 주요내용','1) 계약 상대방 : 미국 소재 제약사

2) 계약 금액 : 147,284,499,200원

3) 의향서 체결일자 : 2023.06.03',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230605800001','3',3,'3. 이사회결의일(결정일) 또는 사실확인일','2023-06-03',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230605800001','3',4,'참석(명)','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230605800001','3',5,'불참(명)','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230605800001','3',6,'- 감사(사외이사가 아닌 감사위원) 참석여부','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230605800001','4',8,'4. 기타 투자판단과 관련한 중요사항','- 상기 계약 금액은 확정된 계약금액 USD 112,534,000에 2023년 6월 5일 최초매매기준율

(USD/KRW 1,308.80)을 적용한 금액임

- 상기 계약 금액은 당사의 최근사업연도 매출액(3,001,295,197,683원)의 4.91%에

해당하는 금액임

- 상기 계약 금액은 양사간 계약상 구속력이 있으며, 향후 본계약을 체결할 경우

확정된 내용을 공시할 예정임

- 계약 기간은 의향서 체결일부터 본계약 체결일까지임

- 계약상대는 경영상 비밀유지 사유로 공시 유보함',NULL,'text','fullwidth');
INSERT INTO exchange_fields VALUES('20230605800001',NULL,9,'※ 관련공시','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230605800001','1',10,'1. 유보사항','계약 상대방',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230605800001','2',11,'2. 유보사유','경영상 비밀유지',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230605800001','3',12,'3. 유보기한','2023-12-31',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230605800006',NULL,1,'정정일자','2023-06-05',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230605800006','1',2,'1. 정정관련 공시서류','단일판매ㆍ공급계약 체결',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230605800006','2',3,'2. 정정관련 공시서류제출일','2021-01-15',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230605800006','3',4,'3. 정정사유','계약금액 및 계약기간 변경',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230605800006','4',7,'정정항목','2. 계약내역
- 계약금액(원)',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230605800006','4',7,'정정전','222,547,813,326',222547813326.0,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230605800006','4',7,'정정후','234,432,963,608',234432963608.0,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230605800006','4',8,'정정항목','2. 계약내역
- 매출액대비(%)',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230605800006','4',8,'정정전','31.72',31.72,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230605800006','4',8,'정정후','33.41',33.41,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230605800006','4',9,'정정항목','5. 계약기간
- 종료일',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230605800006','4',9,'정정전','2024-12-31',NULL,'date','matrix');
INSERT INTO exchange_fields VALUES('20230605800006','4',9,'정정후','2027-12-31',NULL,'date','matrix');
INSERT INTO exchange_fields VALUES('20230605800006','4',10,'정정항목','9. 기타 투자판단과 관련한
중요사항',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230605800006','4',10,'정정전','- 상기 계약금액은 ''투자판단
관련 주요경영사항'' 공시
금액 USD 202,261,031.83에
2021년 1월 15일 최초 매매
기준율 (1,100.30원/$)을
적용한 금액임',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230605800006','4',10,'정정후','- 상기 계약금액은 직전 공시
금액 USD 202,261,031.83
에서 USD 10,801,736.15
증가한 확정금액
USD 213,062,767.98에,
최초공시시점인 2021년 1월
15일의 최초 매매기준율
(1,100.30원/$)을 적용한
금액임',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230605800006',NULL,11,'정정신고(보고)','-',NULL,'na','fullwidth');
INSERT INTO exchange_fields VALUES('20230605800006','1',12,'1. 판매ㆍ공급계약 구분','기타 판매ㆍ공급계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230605800006','1',13,'- 체결계약명','의약품 위탁생산계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230605800006','2',14,'계약금액(원)','234,432,963,608',234432963608.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230605800006','2',15,'최근매출액(원)','701,591,859,755',701591859755.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230605800006','2',16,'매출액대비(%)','33.41',33.41,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230605800006','2',17,'대규모법인여부','해당',NULL,'text','rowspan');
INSERT INTO exchange_fields VALUES('20230605800006','3',18,'3. 계약상대','F.Hoffmann-La Roche Ltd',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230605800006','3',19,'- 회사와의 관계','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230605800006','4',20,'4. 판매ㆍ공급지역','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230605800006','5',21,'시작일','2020-06-01',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230605800006','5',22,'종료일','2027-12-31',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230605800006','6',23,'6. 주요 계약조건','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230605800006','7',24,'7. 계약(수주)일자','2021-01-15',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230605800006','8',25,'유보사유','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230605800006','8',26,'유보기한','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230605800006','9',28,'9. 기타 투자판단과 관련한 중요사항','- 해당 계약은 2020년 6월 8일에 공시된 ''투자판단 관련 주요경영사항''에 대한

원제 의약품 위탁생산 본계약 체결건임

- 상기 계약금액은 직전 공시금액 USD 202,261,031.83에서 USD 10,801,736.15 증가한

확정금액 USD 213,062,767.98에, 최초공시시점인 2021년 1월 15일의 최초 매매기준율

(1,100.30원/$)을 적용한 금액임

- 상기 계약기간 종료일은 생산일정 등 계약조건 변경에 따라 변동 가능함',NULL,'text','fullwidth');
INSERT INTO exchange_fields VALUES('20230605800006',NULL,29,'※ 관련공시','2020-06-08 투자판단 관련 주요경영사항
2021-01-15 단일판매ㆍ공급계약체결',NULL,'text','link');
INSERT INTO exchange_fields VALUES('20230605800274',NULL,1,'정정일자','2023-06-05',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230605800274','1',2,'1. 정정관련 공시서류','신규 시설투자 등',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230605800274','2',3,'2. 정정관련 공시서류제출일','2023-03-17',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230605800274','3',4,'3. 정정사유','투자 종료일 변경',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230605800274','4',7,'정정항목','4. 투자기간
- 종료일',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230605800274','4',7,'정정전','2025-09-30',NULL,'date','matrix');
INSERT INTO exchange_fields VALUES('20230605800274','4',7,'정정후','2025-04-01',NULL,'date','matrix');
INSERT INTO exchange_fields VALUES('20230605800274',NULL,8,'정정신고(보고)','-',NULL,'na','fullwidth');
INSERT INTO exchange_fields VALUES('20230605800274','1',9,'1. 투자구분','별도공장의 신설',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230605800274','1',10,'- 투자대상','송도 제2바이오캠퍼스 내 5공장 신설',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230605800274','2',11,'투자금액(원)','1,980,100,000,000',1980100000000.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230605800274','2',12,'자기자본(원)','8,995,284,255,250',8995284255250.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230605800274','2',13,'자기자본대비(%)','22.01',22.01,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230605800274','2',14,'대규모법인여부','해당',NULL,'text','rowspan');
INSERT INTO exchange_fields VALUES('20230605800274','3',15,'3. 투자목적','바이오의약품 생산 시설 확대를 통한 경쟁력 강화',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230605800274','4',16,'시작일','2023-03-17',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230605800274','4',17,'종료일','2025-04-01',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230605800274','5',18,'5. 이사회결의일(결정일)','2023-03-17',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230605800274','5',19,'참석(명)','4',4.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230605800274','5',20,'불참(명)','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230605800274','5',21,'- 감사(사외이사가 아닌 감사위원) 참석여부','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230605800274','6',22,'유보사유','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230605800274','6',23,'유보기한','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230605800274','7',24,'7. 기타 투자판단과 관련한 중요사항','- 당사 5공장은 180,000L 규모로 건설될 예정임

- 상기 ''2. 투자내역''의 자기자본은 2021년말

연결재무제표 자기자본에, 2022년 자본금 및

자본 잉여금의 증감을 반영함

- 상기 ''4. 투자기간''의 시작일은 이사회 결의일

기준이며, 종료일은 향후 투자 집행과정에서

경영환경의 변화 및 내부 진행일정에 따라

변동될 수 있음

- 본 투자건과 관련된 세부적인 사항의 결정 및

구체적인 실행에 관한 일체의 권한은

대표이사에게 위임함',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230605800274',NULL,25,'※ 관련공시','2023-03-17 신규시설투자등',NULL,'text','link');
INSERT INTO exchange_fields VALUES('20230608800001','1',1,'1. 제목','바이오의약품 위탁생산계약 의향서 체결',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230608800001','2',2,'2. 주요내용','1) 계약 상대방 : Pfizer Ireland Pharmaceuticals

2) 계약 금액 : 535,004,631,900원

3) 의향서 체결일자 : 2023.06.07',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230608800001','3',3,'3. 이사회결의일(결정일) 또는 사실확인일','2023-06-07',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230608800001','3',4,'참석(명)','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230608800001','3',5,'불참(명)','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230608800001','3',6,'- 감사(사외이사가 아닌 감사위원) 참석여부','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230608800001','4',8,'4. 기타 투자판단과 관련한 중요사항','- 상기 계약 금액은 확정된 계약금액 USD 411,383,800에 2023년 6월 8일 최초매매기준율

(USD/KRW 1,300.50)을 적용한 금액임

- 상기 계약 금액은 당사의 최근사업연도 매출액(3,001,295,197,683원)의 17.83%에

해당하는 금액임

- 상기 계약 금액은 양사간 계약상 구속력이 있으며, 향후 본계약을 체결할 경우

확정된 내용을 공시할 예정임

- 계약 기간은 의향서 체결일부터 본계약 체결일까지임',NULL,'text','fullwidth');
INSERT INTO exchange_fields VALUES('20230608800001',NULL,9,'※ 관련공시','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230629800664',NULL,1,'정정일자','2023-06-29',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230629800664','1',2,'1. 정정관련 공시서류','투자판단 관련 주요경영사항',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230629800664','2',3,'2. 정정관련 공시서류제출일','2021-12-23',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230629800664','3',4,'3. 정정사유','고객사와의 협의에 따른 계약기간 및 유보일자 변경',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230629800664','4',7,'정정항목','2. 주요내용
4) 계약기간',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230629800664','4',7,'정정전','2021.10.30 ~ 2023.06.30',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230629800664','4',7,'정정후','2021.10.30 ~ 2023.08.31',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230629800664','4',8,'정정항목','4. 기타 투자판단과 관련한
중요사항',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230629800664','4',8,'정정전','- 계약상대는 경영상 비밀
유지사유로 2023년 6월
30일 이전 공개될 예정
이며, 해당 일자는 추후
변동 가능함',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230629800664','4',8,'정정후','- 계약상대는 경영상 비밀
유지사유로 2023년 8월
31일 이전 공개될 예정
이며, 해당 일자는 추후
변동 가능함',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230629800664','4',9,'정정항목','【공시유보 관련사항】
3. 유보기한',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230629800664','4',9,'정정전','2023-06-30',NULL,'date','matrix');
INSERT INTO exchange_fields VALUES('20230629800664','4',9,'정정후','2023-08-31',NULL,'date','matrix');
INSERT INTO exchange_fields VALUES('20230629800664',NULL,10,'정정신고(보고)','-',NULL,'na','fullwidth');
INSERT INTO exchange_fields VALUES('20230629800664','1',11,'1. 제목','바이오의약품 위탁생산계약 의향서 체결',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230629800664','2',12,'2. 주요내용','1) 계약 상대방 : 유럽 소재 제약사

2) 계약 금액 : 91,369,732,137원

3) 의향서 체결일자 : 2021.10.30

4) 계약기간 : 2021.10.30 ~ 2023.08.31',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230629800664','3',13,'3. 이사회결의일(결정일) 또는 사실확인일','2022-03-30',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230629800664','3',14,'참석(명)','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230629800664','3',15,'불참(명)','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230629800664','3',16,'- 감사(사외이사가 아닌 감사위원) 참석여부','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230629800664','4',18,'4. 기타 투자판단과 관련한 중요사항','- 당사는 2021년 10월 30일 위탁생산계약 의향서를 체결하였고, 2021년 12월 23일

계약상 특정조건이 충족함에 따라 공시를 진행함

- 상기 계약금액은 직전 공시금액 USD 56,581,000에서 고객사의 요청으로 USD 20,122,939

증가한 확정 금액 USD 76,703,939에 2021년 12월 23일 최초 매매기준율

(USD/KRW 1,191.20)을 적용한 금액임

- 상기 계약 금액은 당사의 최근사업연도 매출액(1,164,776,873,641원)의 7.84%에

해당하는 금액임

- 상기 계약 금액은 양사간 계약상 구속력이 있으며, 향후 본계약을 체결할 경우

확정된 내용을 공시할 예정임

- 계약상대는 경영상 비밀유지 사유로 2023년 8월 31일 이전 공개될 예정이며,

해당 일자는 추후 변동 가능함',NULL,'text','fullwidth');
INSERT INTO exchange_fields VALUES('20230629800664',NULL,19,'※ 관련공시','2021-12-23 투자판단 관련 주요경영사항
2022-03-31 투자판단 관련 주요경영사항
2022-06-30 투자판단 관련 주요경영사항
2022-09-13 투자판단 관련 주요경영사항
2022-12-28 투자판단 관련 주요경영사항
2023-03-28 투자판단 관련 주요경영사항',NULL,'text','link');
INSERT INTO exchange_fields VALUES('20230629800664','1',20,'1. 유보사항','계약 상대방',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230629800664','2',21,'2. 유보사유','경영상 비밀유지',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230629800664','3',22,'3. 유보기한','2023-08-31',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230629800701',NULL,1,'정정일자','2023-06-29',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230629800701','1',2,'1. 정정관련 공시서류','투자판단 관련 주요경영사항',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230629800701','2',3,'2. 정정관련 공시서류제출일','2022-04-25',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230629800701','3',4,'3. 정정사유','고객사와의 협의에 따른 계약기간 및 유보일자 변경',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230629800701','4',7,'정정항목','2. 주요내용
4) 계약기간',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230629800701','4',7,'정정전','2022.04.25 ~ 2023.06.30',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230629800701','4',7,'정정후','2022.04.25 ~ 2023.08.31',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230629800701','4',8,'정정항목','4. 기타 투자판단과 관련한
중요사항',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230629800701','4',8,'정정전','- 계약상대는 경영상 비밀
유지사유로 2023년 6월
30일 이전 공개될 예정
이며, 해당일자는 추후
변동 가능함',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230629800701','4',8,'정정후','- 계약상대는 경영상 비밀
유지사유로 2023년 8월
31일 이전 공개될 예정
이며, 해당일자는 추후
변동 가능함',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230629800701','4',9,'정정항목','【공시유보 관련사항】
3. 유보기한',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230629800701','4',9,'정정전','2023-06-30',NULL,'date','matrix');
INSERT INTO exchange_fields VALUES('20230629800701','4',9,'정정후','2023-08-31',NULL,'date','matrix');
INSERT INTO exchange_fields VALUES('20230629800701',NULL,10,'정정신고(보고)','-',NULL,'na','fullwidth');
INSERT INTO exchange_fields VALUES('20230629800701','1',11,'1. 제목','바이오의약품 위탁생산계약 의향서 체결',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230629800701','2',12,'2. 주요내용','1) 계약 상대방 : 유럽 소재 제약사

2) 계약 금액 : 154,093,728,300원

3) 의향서 체결일자 : 2022.04.25

4) 계약기간 : 2022.04.25 ~ 2023.08.31',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230629800701','3',13,'3. 이사회결의일(결정일) 또는 사실확인일','2022-04-25',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230629800701','3',14,'참석(명)','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230629800701','3',15,'불참(명)','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230629800701','3',16,'- 감사(사외이사가 아닌 감사위원) 참석여부','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230629800701','4',18,'4. 기타 투자판단과 관련한 중요사항','- 상기 계약 금액은 확정 계약금액 USD 124,099,000에 2022년 4월 25일 최초매매기준율

(USD/KRW 1,241.70)을 적용한 금액이며, 당사의 최근사업연도 매출액

(1,568,006,928,039원)의 9.38%에 해당하는 금액임

- 상기 계약 금액은 양사간 계약상 구속력이 있으며, 향후 본계약을 체결할 경우

확정된 내용을 공시할 예정임

- 계약상대는 경영상 비밀유지 사유로 2023년 8월 31일 이전 공개될 예정이며,

해당 일자는 추후 변동 가능함',NULL,'text','fullwidth');
INSERT INTO exchange_fields VALUES('20230629800701',NULL,19,'※ 관련공시','2022-04-25 투자판단 관련 주요경영사항
2022-08-31 투자판단 관련 주요경영사항
2022-12-28 투자판단 관련 주요경영사항
2023-03-28 투자판단 관련 주요경영사항',NULL,'text','link');
INSERT INTO exchange_fields VALUES('20230629800701','1',20,'1. 유보사항','계약 상대방',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230629800701','2',21,'2. 유보사유','경영상 비밀유지',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230629800701','3',22,'3. 유보기한','2023-08-31',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230704800001',NULL,1,'정정일자','2023-07-04',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230704800001','1',2,'1. 정정관련 공시서류','단일판매·공급계약 체결',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230704800001','2',3,'2. 정정관련 공시서류제출일','2023-03-02',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230704800001','3',4,'3. 정정사유','고객사의 요청에 따른 계약금액 변경',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230704800001','4',7,'정정항목','2. 계약내역
- 계약금액(원)',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230704800001','4',7,'정정전','240,993,039,040',240993039040.0,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230704800001','4',7,'정정후','495,278,073,440',495278073440.0,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230704800001','4',8,'정정항목','2. 계약내역
- 매출액대비(%)',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230704800001','4',8,'정정전','15.37',15.37,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230704800001','4',8,'정정후','31.59',31.59,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230704800001','4',9,'정정항목','9. 기타 투자판단과 관련한
중요사항',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230704800001','4',9,'정정전','- 상기 계약금액은 확정 계약
금액(USD 182,681,200)에,
2023년 3월 2일 최초 매매
기준율(USD/KRW 1,319.20)을
적용한 금액임',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230704800001','4',9,'정정후','- 상기 계약금액은 직전 공시
금액 USD 182,681,200에서,
고객사의 요청으로
USD 192,757,000이 증가한
확정 금액
USD 375,438,200에, 최초
공시시점인 2023년 3월 2일
최초 매매기준율
(USD/KRW 1,319.20)을
적용한 금액임

- 금번에 증가한 금액
USD 192,757,000은
''23.6.8일 공시한 ''투자
판단 관련 주요경영사항''의
계약 금액(USD 411,383,800)
일부임',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230704800001',NULL,10,'정정신고(보고)','-',NULL,'na','fullwidth');
INSERT INTO exchange_fields VALUES('20230704800001','1',11,'1. 판매ㆍ공급계약 구분','기타 판매ㆍ공급계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230704800001','1',12,'- 체결계약명','의약품 위탁생산계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230704800001','2',13,'계약금액(원)','495,278,073,440',495278073440.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230704800001','2',14,'최근매출액(원)','1,568,006,928,039',1568006928039.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230704800001','2',15,'매출액대비(%)','31.59',31.59,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230704800001','2',16,'대규모법인여부','해당',NULL,'text','rowspan');
INSERT INTO exchange_fields VALUES('20230704800001','3',17,'3. 계약상대','Pfizer Ireland Pharmaceuticals',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230704800001','3',18,'- 회사와의 관계','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230704800001','4',19,'4. 판매ㆍ공급지역','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230704800001','5',20,'시작일','2023-02-20',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230704800001','5',21,'종료일','2029-12-31',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230704800001','6',22,'6. 주요 계약조건','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230704800001','7',23,'7. 계약(수주)일자','2023-02-28',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230704800001','8',24,'유보사유','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230704800001','8',25,'유보기한','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230704800001','9',27,'9. 기타 투자판단과 관련한 중요사항','- 상기 계약금액은 직전 공시 금액 USD 182,681,200에서, 고객사의 요청으로

USD 192,757,000이 증가한 확정 금액 USD 375,438,200에, 최초 공시시점인

2023년 3월 2일 최초 매매기준율(USD/KRW 1,319.20)을 적용한 금액임

- 금번에 증가한 금액 USD 192,757,000은 ''23.6.8일 공시한 ''투자판단 관련

주요경영사항''의 계약 금액(USD 411,383,800) 일부임

- 상기 최근매출액은 2021년 연결재무제표 기준임

- 상기 계약기간 종료일은 생산일정 등 계약조건 변경에 따라 변동 가능함',NULL,'text','fullwidth');
INSERT INTO exchange_fields VALUES('20230704800001',NULL,28,'※ 관련공시','2023-03-02 단일판매ㆍ공급계약체결
2023-06-08 투자판단 관련 주요경영사항',NULL,'text','link');
INSERT INTO exchange_fields VALUES('20230704800004','1',1,'1. 판매ㆍ공급계약 구분','기타 판매ㆍ공급계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230704800004','1',2,'- 체결계약명','의약품 위탁생산계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230704800004','2',3,'계약금액(원)','922,746,708,000',922746708000.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230704800004','2',4,'최근매출액(원)','3,001,295,197,683',3001295197683.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230704800004','2',5,'매출액대비(%)','30.74',30.74,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230704800004','2',6,'대규모법인여부','해당',NULL,'text','rowspan');
INSERT INTO exchange_fields VALUES('20230704800004','3',7,'3. 계약상대','Pfizer Ireland Pharmaceuticals',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230704800004','3',8,'- 회사와의 관계','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230704800004','4',9,'4. 판매ㆍ공급지역','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230704800004','5',10,'시작일','2023-06-30',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230704800004','5',11,'종료일','2029-12-31',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230704800004','6',12,'6. 주요 계약조건','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230704800004','7',13,'7. 계약(수주)일자','2023-07-03',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230704800004','8',14,'유보사유','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230704800004','8',15,'유보기한','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230704800004','9',17,'9. 기타 투자판단과 관련한 중요사항','- 해당 계약은 2023년 6월 8일에 공시된 ''투자판단 관련 주요경영사항''에 대한 본계약

체결건임

- 상기 계약금액은 2023년 6월 8일 공시된 ''투자판단 관련 주요경영사항'' 계약금액

(USD 411,383,800)의 일부인 USD 218,626,800에서 USD 485,760,000 증가한

USD 704,386,800에 2023년 7월 4일 최초 매매기준율 (USD/KRW 1,310.00)을 적용한

금액임

- 상기 계약기간 종료일은 생산일정 등 계약조건 변경에 따라 변동 가능함',NULL,'text','fullwidth');
INSERT INTO exchange_fields VALUES('20230704800004',NULL,18,'※ 관련공시','2023-06-08 투자판단 관련 주요경영사항',NULL,'text','link');
INSERT INTO exchange_fields VALUES('20230710800001','1',1,'1. 판매ㆍ공급계약 구분','기타 판매ㆍ공급계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230710800001','1',2,'- 체결계약명','의약품 위탁생산계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230710800001','2',3,'계약금액(원)','511,058,082,720',511058082720.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230710800001','2',4,'최근매출액(원)','3,001,295,197,683',3001295197683.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230710800001','2',5,'매출액대비(%)','17.03',17.03,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230710800001','2',6,'대규모법인여부','해당',NULL,'text','rowspan');
INSERT INTO exchange_fields VALUES('20230710800001','3',7,'3. 계약상대','Novartis Pharma AG',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230710800001','3',8,'- 회사와의 관계','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230710800001','4',9,'4. 판매ㆍ공급지역','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230710800001','5',10,'시작일','2023-01-01',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230710800001','5',11,'종료일','2028-12-31',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230710800001','6',12,'6. 주요 계약조건','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230710800001','7',13,'7. 계약(수주)일자','2023-07-07',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230710800001','8',14,'유보사유','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230710800001','8',15,'유보기한','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230710800001','9',17,'9. 기타 투자판단과 관련한 중요사항','- 해당 계약은 2022년 6월 7일에 공시한 ''투자판단 관련 주요경영사항''에 대한

본계약 체결건임

- 상기 계약금액은 2022년 6월 7일에 공시한 ''투자판단 관련 주요경영사항''에서의

계약금액 (USD 81,000,000)에서, USD 309,926,400이 증가된 확정 계약금액

(USD 390,926,400)에, 2023년 7월 10일 최초 매매기준율(KRW/USD 1,307.30)을 적용한

금액임

- 상기 계약기간 종료일은 생산일정 등 계약조건 변경에 따라 변동 가능함',NULL,'text','fullwidth');
INSERT INTO exchange_fields VALUES('20230710800001',NULL,18,'※ 관련공시','2022-06-07 투자판단 관련 주요경영사항',NULL,'text','link');
INSERT INTO exchange_fields VALUES('20230731800350',NULL,1,'정정일자','2023-07-31',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230731800350','1',2,'1. 정정관련 공시서류','단일판매·공급계약 체결',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230731800350','2',3,'2. 정정관련 공시서류제출일','2020-05-22',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230731800350','3',4,'3. 정정사유','고객사의 요청에 따른 계약금액 변경',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230731800350','4',7,'정정항목','2. 계약내역
- 계약금액(원)',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230731800350','4',7,'정정전','706,024,443,075',706024443075.0,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230731800350','4',7,'정정후','725,693,799,075',725693799075.0,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230731800350','4',8,'정정항목','2. 계약내역
- 매출액대비(%)',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230731800350','4',8,'정정전','100.63',100.63,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230731800350','4',8,'정정후','103.44',103.44,'numeric','matrix');
INSERT INTO exchange_fields VALUES('20230731800350','4',9,'정정항목','9. 기타 투자판단과 관련한
중요사항',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230731800350','4',9,'정정전','- 상기 계약금액은 직전 공시
금액 USD 542,992,125에서
고객사 요청으로
USD 32,040,000이 증가한
확정금액 USD 575,032,125
에, 최초공시시점인 2020년
5월 21일 최초 매매기준율
(1,227.80원/$)을 적용한
금액임',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230731800350','4',9,'정정후','- 상기 계약금액은 직전 공시
금액 USD 575,032,125에서
고객사 요청으로
USD 16,020,000이 증가한
확정금액 USD 591,052,125
에, 최초공시시점인 2020년
5월 21일 최초 매매기준율
(1,227.80원/$)을 적용한
금액임',NULL,'text','matrix');
INSERT INTO exchange_fields VALUES('20230731800350',NULL,10,'정정신고(보고)','-',NULL,'na','fullwidth');
INSERT INTO exchange_fields VALUES('20230731800350','1',11,'1. 판매ㆍ공급계약 구분','기타 판매ㆍ공급계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230731800350','1',12,'- 체결계약명','의약품 위탁생산계약',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230731800350','2',13,'계약금액(원)','725,693,799,075',725693799075.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230731800350','2',14,'최근매출액(원)','701,591,859,755',701591859755.0,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230731800350','2',15,'매출액대비(%)','103.44',103.44,'numeric','rowspan');
INSERT INTO exchange_fields VALUES('20230731800350','2',16,'대규모법인여부','해당',NULL,'text','rowspan');
INSERT INTO exchange_fields VALUES('20230731800350','3',17,'3. 계약상대','GlaxoSmithKline Trading Services Limited',NULL,'text','alternate');
INSERT INTO exchange_fields VALUES('20230731800350','3',18,'- 회사와의 관계','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230731800350','4',19,'4. 판매ㆍ공급지역','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230731800350','5',20,'시작일','2020-05-21',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230731800350','5',21,'종료일','2028-12-31',NULL,'date','rowspan');
INSERT INTO exchange_fields VALUES('20230731800350','6',22,'6. 주요 계약조건','-',NULL,'na','alternate');
INSERT INTO exchange_fields VALUES('20230731800350','7',23,'7. 계약(수주)일자','2022-02-08',NULL,'date','alternate');
INSERT INTO exchange_fields VALUES('20230731800350','8',24,'유보사유','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230731800350','8',25,'유보기한','-',NULL,'na','rowspan');
INSERT INTO exchange_fields VALUES('20230731800350','9',27,'9. 기타 투자판단과 관련한 중요사항','- 해당 계약은 2020년 4월 22일에 공시한 ''투자판단 관련 주요경영사항''에 대한

본계약 체결건임

- 상기 계약금액은 직전 공시금액 USD 575,032,125에서 고객사 요청으로 USD 16,020,000이

증가한 확정금액 USD 591,052,125에, 최초공시시점인 2020년 5월 21일 최초 매매기준율

(1,227.80원/$)을 적용한 금액임

- 고객사 수요 증가시 협의 후 확정 계약금액이 추가로 증가할 수 있음',NULL,'text','fullwidth');
INSERT INTO exchange_fields VALUES('20230731800350',NULL,28,'※ 관련공시','2020-04-22 투자판단 관련 주요경영사항
2020-05-22 단일판매ㆍ공급계약체결
2020-12-22 단일판매ㆍ공급계약체결
2021-11-22 단일판매ㆍ공급계약체결
2021-11-22 단일판매ㆍ공급계약체결
2022-02-08 단일판매ㆍ공급계약체결
2023-02-06 단일판매ㆍ공급계약체결
2023-02-06 단일판매ㆍ공급계약체결
2023-04-26 단일판매ㆍ공급계약체결',NULL,'text','link');
INSERT INTO corrections VALUES('20230206800712','exchange','00877059','20200805','exchange:2. 정정관련 공시서류제출일',NULL,'고객사의 요청에 따른 계약금액 변경','2. 정정관련 공시서류제출일');
INSERT INTO corrections VALUES('20230206800778','exchange','00877059','20200522','exchange:2. 정정관련 공시서류제출일',NULL,'고객사의 요청에 따른 계약금액 변경','2. 정정관련 공시서류제출일');
INSERT INTO corrections VALUES('20230306800412','exchange','00877059','20220328','exchange:2. 정정관련 공시서류제출일',NULL,'고객사의 요청에 따른 계약금액 변경','2. 정정관련 공시서류제출일');
INSERT INTO corrections VALUES('20230328801361','exchange','00877059','20211223','exchange:2. 정정관련 공시서류제출일',NULL,'고객사와의 협의에 따른 계약기간 및 유보일자 변경','2. 정정관련 공시서류제출일');
INSERT INTO corrections VALUES('20230328801524','exchange','00877059','20220425','exchange:2. 정정관련 공시서류제출일',NULL,'고객사와의 협의에 따른 계약기간 및 유보일자 변경','2. 정정관련 공시서류제출일');
INSERT INTO corrections VALUES('20230426800350','exchange','00877059','20200805','exchange:2. 정정관련 공시서류제출일',NULL,'고객사의 요청에 따른 계약금액 변경','2. 정정관련 공시서류제출일');
INSERT INTO corrections VALUES('20230426800398','exchange','00877059','20200522','exchange:2. 정정관련 공시서류제출일',NULL,'고객사의 요청에 따른 계약금액 변경','2. 정정관련 공시서류제출일');
INSERT INTO corrections VALUES('20230605800006','exchange','00877059','20210115','exchange:2. 정정관련 공시서류제출일',NULL,'계약금액 및 계약기간 변경','2. 정정관련 공시서류제출일');
INSERT INTO corrections VALUES('20230605800274','exchange','00877059','20230317','exchange:2. 정정관련 공시서류제출일','20230317800146','투자 종료일 변경','2. 정정관련 공시서류제출일');
INSERT INTO corrections VALUES('20230629800664','exchange','00877059','20211223','exchange:2. 정정관련 공시서류제출일',NULL,'고객사와의 협의에 따른 계약기간 및 유보일자 변경','2. 정정관련 공시서류제출일');
INSERT INTO corrections VALUES('20230629800701','exchange','00877059','20220425','exchange:2. 정정관련 공시서류제출일',NULL,'고객사와의 협의에 따른 계약기간 및 유보일자 변경','2. 정정관련 공시서류제출일');
INSERT INTO corrections VALUES('20230704800001','exchange','00877059','20230302','exchange:2. 정정관련 공시서류제출일','20230302800001','고객사의 요청에 따른 계약금액 변경','2. 정정관련 공시서류제출일');
INSERT INTO corrections VALUES('20230731800350','exchange','00877059','20200522','exchange:2. 정정관련 공시서류제출일',NULL,'고객사의 요청에 따른 계약금액 변경','2. 정정관련 공시서류제출일');
INSERT INTO correction_items VALUES('20230206800712',0,'2. 계약내역 - 계약금액(원)','고객사의 요청에 따른 계약금액 변경','270,765,248,908','257,732,228,908','numeric');
INSERT INTO correction_items VALUES('20230206800712',1,'2. 계약내역 - 매출액대비(%)','고객사의 요청에 따른 계약금액 변경','38.59','36.74','numeric');
INSERT INTO correction_items VALUES('20230206800712',2,'2. 계약기간 - 종료일','고객사의 요청에 따른 계약금액 변경','2023-12-31','2024-12-31','date');
INSERT INTO correction_items VALUES('20230206800712',3,'9. 기타 투자판단과 관련한 중요사항','고객사의 요청에 따른 계약금액 변경','- 상기 계약금액은 직전 공시 금액 USD 194,646,568에서 고객사의 요청으로 USD 32,220,000 증가한 확정금액 USD 226,866,568 에, 최초공시시점인 2020년 8월 5일 최초 매매기준율 (1,193.50 KRW/USD)을 적용한 금액임','- 상기 계약금액은 직전 공시 금액 USD 226,866,568에서 고객사의 요청으로 USD 10,920,000 감소한 확정금액 USD 215,946,568 에, 최초공시시점인 2020년 8월 5일 최초 매매기준율 (1,193.50 KRW/USD)을 적용한 금액임 - 금번 변동된 계약금액 USD 10,920,000은 고객사 와의 다른 계약금액 증가로 대체됨','text');
INSERT INTO correction_items VALUES('20230206800778',0,'2. 계약내역 - 계약금액(원)','고객사의 요청에 따른 계약금액 변경','620,495,895,075','666,685,731,075','numeric');
INSERT INTO correction_items VALUES('20230206800778',1,'2. 계약내역 - 매출액대비(%)','고객사의 요청에 따른 계약금액 변경','88.44','95.02','numeric');
INSERT INTO correction_items VALUES('20230206800778',2,'9. 기타 투자판단과 관련한 중요사항','고객사의 요청에 따른 계약금액 변경','- 상기 계약금액은 직전 공시 금액 USD 414,352,125에서 고객사 요청으로 USD 91,020,000이 증가한 확정금액 USD 505,372,125 에, 최초공시시점인 2020년 5월 21일 최초 매매기준율 (1,227.80원/$)을 적용한 금액임','- 상기 계약금액은 직전 공시 금액 USD 505,372,125에서 고객사 요청으로 USD 37,620,000이 증가한 확정금액 USD 542,992,125 에, 최초공시시점인 2020년 5월 21일 최초 매매기준율 (1,227.80원/$)을 적용한 금액임','text');
INSERT INTO correction_items VALUES('20230306800412',0,'2. 계약내역 - 계약금액(원)','고객사의 요청에 따른 계약금액 변경','112,133,915,790','327,826,300,620','numeric');
INSERT INTO correction_items VALUES('20230306800412',1,'2. 계약내역 - 매출액대비(%)','고객사의 요청에 따른 계약금액 변경','9.63','28.14','numeric');
INSERT INTO correction_items VALUES('20230306800412',2,'9. 기타 투자판단과 관련한 중요사항','고객사의 요청에 따른 계약금액 변경','- 해당 계약은 2019년 12월 20일에 최초 체결되었으며, 고객사의 수요증가로 확정 매출액이 USD 92,041,300 으로 증가한 건임. 상기 계약금액은 2022년 3월 28일 최초 매매기준율 (USD/KRW 1,219.40)을 적용한 금액임 - 향후 고객사와의 추가 협의 등을 통해 확정 계약금액은 USD 177,454,600으로 증가할 수 있음','- 해당 계약은 2019년 12월 20일에 최초 체결되었으며, 상기 계약금액은 직전 공시 금액 USD 92,041,300에서 고객사의 요청으로 USD 176,801,000 증가한 확정 금액 USD 268,842,300 에, 최초공시시점인 2022년 3월 28일 최초 매매기준율 (USD/KRW 1,219.40)을 적용한 금액임','text');
INSERT INTO correction_items VALUES('20230328801361',0,'2. 주요내용 4) 계약기간','고객사와의 협의에 따른 계약기간 및 유보일자 변경','2021.10.30 ~ 2023.03.31','2021.10.30 ~ 2023.06.30','text');
INSERT INTO correction_items VALUES('20230328801361',1,'4. 기타 투자판단과 관련한 중요사항','고객사와의 협의에 따른 계약기간 및 유보일자 변경','- 계약상대는 경영상 비밀 유지사유로 2023년 3월 31일 이전 공개될 예정 이며, 해당 일자는 추후 변동 가능함','- 계약상대는 경영상 비밀 유지사유로 2023년 6월 30일 이전 공개될 예정 이며, 해당 일자는 추후 변동 가능함','text');
INSERT INTO correction_items VALUES('20230328801361',2,'【공시유보 관련사항】 3. 유보기한','고객사와의 협의에 따른 계약기간 및 유보일자 변경','2023-03-31','2023-06-30','date');
INSERT INTO correction_items VALUES('20230328801524',0,'2. 주요내용 4) 계약기간','고객사와의 협의에 따른 계약기간 및 유보일자 변경','2022.04.25 ~ 2023.03.31','2022.04.25 ~ 2023.06.30','text');
INSERT INTO correction_items VALUES('20230328801524',1,'4. 기타 투자판단과 관련한 중요사항','고객사와의 협의에 따른 계약기간 및 유보일자 변경','- 계약상대는 경영상 비밀 유지사유로 2023년 3월 31일 이전 공개될 예정 이며, 해당일자는 추후 변동 가능함','- 계약상대는 경영상 비밀 유지사유로 2023년 6월 30일 이전 공개될 예정 이며, 해당일자는 추후 변동 가능함','text');
INSERT INTO correction_items VALUES('20230328801524',2,'【공시유보 관련사항】 3. 유보기한','고객사와의 협의에 따른 계약기간 및 유보일자 변경','2023-03-31','2023-06-30','date');
INSERT INTO correction_items VALUES('20230426800350',0,'2. 계약내역 - 계약금액(원)','고객사의 요청에 따른 계약금액 변경','257,732,228,908','219,492,488,908','numeric');
INSERT INTO correction_items VALUES('20230426800350',1,'2. 계약내역 - 매출액대비(%)','고객사의 요청에 따른 계약금액 변경','36.74','31.28','numeric');
INSERT INTO correction_items VALUES('20230426800350',2,'9. 기타 투자판단과 관련한 중요사항','고객사의 요청에 따른 계약금액 변경','- 상기 계약금액은 직전 공시 금액 USD 226,866,568에서 고객사의 요청으로 USD 10,920,000 감소한 확정 금액 USD 215,946,568에, 최초공시시점인 2020년 8월 5일 최초 매매기준율 (1,193.50 KRW/USD)을 적용한 금액임 - 금번 변동된 계약금액 USD 10,920,000은 고객사와의 다른 계약금액 증가로 대체됨','- 상기 계약금액은 직전 공시 금액 USD 215,946,568에서 고객사의 요청으로 USD 32,040,000 감소한 확정 금액 USD 183,906,568에, 최초공시시점인 2020년 8월 5일 최초 매매기준율 (1,193.50 KRW/USD)을 적용한 금액임 - 금번 변동된 계약금액 USD 32,040,000은 고객사와의 다른 계약금액 증가로 대체됨','text');
INSERT INTO correction_items VALUES('20230426800398',0,'2. 계약내역 - 계약금액(원)','고객사의 요청에 따른 계약금액 변경','666,685,731,075','706,024,443,075','numeric');
INSERT INTO correction_items VALUES('20230426800398',1,'2. 계약내역 - 매출액대비(%)','고객사의 요청에 따른 계약금액 변경','95.02','100.63','numeric');
INSERT INTO correction_items VALUES('20230426800398',2,'9. 기타 투자판단과 관련한 중요사항','고객사의 요청에 따른 계약금액 변경','- 상기 계약금액은 직전 공시 금액 USD 505,372,125에서 고객사 요청으로 USD 37,620,000이 증가한 확정금액 USD 542,992,125 에, 최초공시시점인 2020년 5월 21일 최초 매매기준율 (1,227.80원/$)을 적용한 금액임','- 상기 계약금액은 직전 공시 금액 USD 542,992,125에서 고객사 요청으로 USD 32,040,000이 증가한 확정금액 USD 575,032,125 에, 최초공시시점인 2020년 5월 21일 최초 매매기준율 (1,227.80원/$)을 적용한 금액임','text');
INSERT INTO correction_items VALUES('20230605800006',0,'2. 계약내역 - 계약금액(원)','계약금액 및 계약기간 변경','222,547,813,326','234,432,963,608','numeric');
INSERT INTO correction_items VALUES('20230605800006',1,'2. 계약내역 - 매출액대비(%)','계약금액 및 계약기간 변경','31.72','33.41','numeric');
INSERT INTO correction_items VALUES('20230605800006',2,'5. 계약기간 - 종료일','계약금액 및 계약기간 변경','2024-12-31','2027-12-31','date');
INSERT INTO correction_items VALUES('20230605800006',3,'9. 기타 투자판단과 관련한 중요사항','계약금액 및 계약기간 변경','- 상기 계약금액은 ''투자판단 관련 주요경영사항'' 공시 금액 USD 202,261,031.83에 2021년 1월 15일 최초 매매 기준율 (1,100.30원/$)을 적용한 금액임','- 상기 계약금액은 직전 공시 금액 USD 202,261,031.83 에서 USD 10,801,736.15 증가한 확정금액 USD 213,062,767.98에, 최초공시시점인 2021년 1월 15일의 최초 매매기준율 (1,100.30원/$)을 적용한 금액임','text');
INSERT INTO correction_items VALUES('20230605800274',0,'4. 투자기간 - 종료일','투자 종료일 변경','2025-09-30','2025-04-01','date');
INSERT INTO correction_items VALUES('20230629800664',0,'2. 주요내용 4) 계약기간','고객사와의 협의에 따른 계약기간 및 유보일자 변경','2021.10.30 ~ 2023.06.30','2021.10.30 ~ 2023.08.31','text');
INSERT INTO correction_items VALUES('20230629800664',1,'4. 기타 투자판단과 관련한 중요사항','고객사와의 협의에 따른 계약기간 및 유보일자 변경','- 계약상대는 경영상 비밀 유지사유로 2023년 6월 30일 이전 공개될 예정 이며, 해당 일자는 추후 변동 가능함','- 계약상대는 경영상 비밀 유지사유로 2023년 8월 31일 이전 공개될 예정 이며, 해당 일자는 추후 변동 가능함','text');
INSERT INTO correction_items VALUES('20230629800664',2,'【공시유보 관련사항】 3. 유보기한','고객사와의 협의에 따른 계약기간 및 유보일자 변경','2023-06-30','2023-08-31','date');
INSERT INTO correction_items VALUES('20230629800701',0,'2. 주요내용 4) 계약기간','고객사와의 협의에 따른 계약기간 및 유보일자 변경','2022.04.25 ~ 2023.06.30','2022.04.25 ~ 2023.08.31','text');
INSERT INTO correction_items VALUES('20230629800701',1,'4. 기타 투자판단과 관련한 중요사항','고객사와의 협의에 따른 계약기간 및 유보일자 변경','- 계약상대는 경영상 비밀 유지사유로 2023년 6월 30일 이전 공개될 예정 이며, 해당일자는 추후 변동 가능함','- 계약상대는 경영상 비밀 유지사유로 2023년 8월 31일 이전 공개될 예정 이며, 해당일자는 추후 변동 가능함','text');
INSERT INTO correction_items VALUES('20230629800701',2,'【공시유보 관련사항】 3. 유보기한','고객사와의 협의에 따른 계약기간 및 유보일자 변경','2023-06-30','2023-08-31','date');
INSERT INTO correction_items VALUES('20230704800001',0,'2. 계약내역 - 계약금액(원)','고객사의 요청에 따른 계약금액 변경','240,993,039,040','495,278,073,440','numeric');
INSERT INTO correction_items VALUES('20230704800001',1,'2. 계약내역 - 매출액대비(%)','고객사의 요청에 따른 계약금액 변경','15.37','31.59','numeric');
INSERT INTO correction_items VALUES('20230704800001',2,'9. 기타 투자판단과 관련한 중요사항','고객사의 요청에 따른 계약금액 변경','- 상기 계약금액은 확정 계약 금액(USD 182,681,200)에, 2023년 3월 2일 최초 매매 기준율(USD/KRW 1,319.20)을 적용한 금액임','- 상기 계약금액은 직전 공시 금액 USD 182,681,200에서, 고객사의 요청으로 USD 192,757,000이 증가한 확정 금액 USD 375,438,200에, 최초 공시시점인 2023년 3월 2일 최초 매매기준율 (USD/KRW 1,319.20)을 적용한 금액임 - 금번에 증가한 금액 USD 192,757,000은 ''23.6.8일 공시한 ''투자 판단 관련 주요경영사항''의 계약 금액(USD 411,383,800) 일부임','text');
INSERT INTO correction_items VALUES('20230731800350',0,'2. 계약내역 - 계약금액(원)','고객사의 요청에 따른 계약금액 변경','706,024,443,075','725,693,799,075','numeric');
INSERT INTO correction_items VALUES('20230731800350',1,'2. 계약내역 - 매출액대비(%)','고객사의 요청에 따른 계약금액 변경','100.63','103.44','numeric');
INSERT INTO correction_items VALUES('20230731800350',2,'9. 기타 투자판단과 관련한 중요사항','고객사의 요청에 따른 계약금액 변경','- 상기 계약금액은 직전 공시 금액 USD 542,992,125에서 고객사 요청으로 USD 32,040,000이 증가한 확정금액 USD 575,032,125 에, 최초공시시점인 2020년 5월 21일 최초 매매기준율 (1,227.80원/$)을 적용한 금액임','- 상기 계약금액은 직전 공시 금액 USD 575,032,125에서 고객사 요청으로 USD 16,020,000이 증가한 확정금액 USD 591,052,125 에, 최초공시시점인 2020년 5월 21일 최초 매매기준율 (1,227.80원/$)을 적용한 금액임','text');
COMMIT;
