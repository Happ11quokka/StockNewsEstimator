BEGIN TRANSACTION;
CREATE TABLE correction_items(rcept_no TEXT, seq INT, item TEXT, reason TEXT,
  before_val TEXT, after_val TEXT, value_kind TEXT);
INSERT INTO "correction_items" VALUES('20260108800480',0,'2. 계약내역 - 계약금액(원)','계약금액 및 계약기간 변경','310,731,797,530','359,775,039,360','numeric');
INSERT INTO "correction_items" VALUES('20260108800480',1,'2. 계약내역 - 매출액대비(%)','계약금액 및 계약기간 변경','7.23','8.37','numeric');
INSERT INTO "correction_items" VALUES('20260108800480',2,'5. 계약기간 - 종료일','계약금액 및 계약기간 변경','2030-10-30','2032-01-30','date');
INSERT INTO "correction_items" VALUES('20260108800480',3,'9. 기타 투자판단과 관련한 중요사항','계약금액 및 계약기간 변경','(...) - 본 계약에 포함되었으나 아직 발효되지 않은 옵션품목은 2025년 추가 발효 예정임. - 상기 2. 계약내역의 계약금액은 부가가치세를 제외한 금액으로 NOK 2,375,807,000을 계약체결일(7/5일) 매매기준율(1NOK = 130.79원)을 적용하여 환산한 금액임. (...)','(...) - 상기 2. 계약내역의 계약금액은 부가가치세를 제외한 금액으로 NOK 2,750,784,000을 계약체결일(7/5일) 매매기준율(1NOK = 130.79원)을 적용하여 환산한 금액임. (...)','text');
INSERT INTO "correction_items" VALUES('20260316801067',0,'2.계약내역-계약금액(원)','계약금액 변경','550,000,000,000','423,720,000,000','numeric');
CREATE TABLE corrections(rcept_no TEXT PRIMARY KEY, doc_group TEXT, corp_code TEXT,
  orig_submit_date TEXT, orig_submit_date_src TEXT, orig_rcept_no TEXT, reason TEXT, label_seen TEXT);
INSERT INTO "corrections" VALUES('20260108800480','exchange','01316245','20250618','exchange:2. 정정관련 공시서류제출일',NULL,'계약금액 및 계약기간 변경','2. 정정관련 공시서류제출일');
INSERT INTO "corrections" VALUES('20260316801067','exchange','00126478','20251128','exchange:2. 정정관련 공시서류제출일','20251128800865','계약금액 변경','2. 정정관련 공시서류제출일');
CREATE TABLE documents(rcept_no TEXT PRIMARY KEY, corp_code TEXT, corp_name TEXT, doc_group TEXT,
  doc_subtype TEXT, report_nm TEXT, report_nm_norm TEXT, rcept_dt TEXT, flr_nm TEXT,
  is_correction INT, base_year INT, base_month INT, dir_path TEXT, body_file TEXT, n_files INT);
INSERT INTO "documents" VALUES('20260102800222','00126478','삼성중공업','exchange','단일판매공급계약체결','단일판매ㆍ공급계약체결','단일판매ㆍ공급계약체결','20260102','삼성중공업',0,NULL,NULL,NULL,'20260102800222.xml',1);
INSERT INTO "documents" VALUES('20260108800480','01316245','효성중공업','exchange','단일판매공급계약체결','[기재정정]단일판매ㆍ공급계약체결','단일판매ㆍ공급계약체결','20260108','효성중공업',1,NULL,NULL,NULL,'20260108800480.xml',1);
INSERT INTO "documents" VALUES('20260316801038','00126478','삼성중공업','exchange','단일판매공급계약해지','단일판매ㆍ공급계약해지','단일판매ㆍ공급계약해지','20260316','삼성중공업',0,NULL,NULL,NULL,'20260316801038.xml',1);
INSERT INTO "documents" VALUES('20260316801067','00126478','삼성중공업','exchange','단일판매공급계약체결','[기재정정]단일판매ㆍ공급계약체결','단일판매ㆍ공급계약체결','20260316','삼성중공업',1,NULL,NULL,NULL,'20260316801067.xml',1);
CREATE TABLE exchange_fields(rcept_no TEXT, item_no TEXT, seq INT, label TEXT, value TEXT,
      value_num REAL, value_kind TEXT, extract_mode TEXT);
INSERT INTO "exchange_fields" VALUES('20260102800222','1',1,'1. 판매ㆍ공급계약 구분','공사수주',NULL,'text','alternate');
INSERT INTO "exchange_fields" VALUES('20260102800222','1',2,'- 체결계약명','LNG운반선 2척',NULL,'text','alternate');
INSERT INTO "exchange_fields" VALUES('20260102800222','2',3,'계약금액(원)','721,100,000,000',721100000000.0,'numeric','rowspan');
INSERT INTO "exchange_fields" VALUES('20260102800222','2',4,'최근매출액(원)','9,903,100,000,000',9903100000000.0,'numeric','rowspan');
INSERT INTO "exchange_fields" VALUES('20260102800222','2',5,'매출액대비(%)','7.3',7.3,'numeric','rowspan');
INSERT INTO "exchange_fields" VALUES('20260102800222','2',6,'대규모법인여부','해당',NULL,'text','rowspan');
INSERT INTO "exchange_fields" VALUES('20260102800222','3',7,'3. 계약상대','오세아니아 지역 선주',NULL,'text','alternate');
INSERT INTO "exchange_fields" VALUES('20260102800222','3',8,'- 회사와의 관계','-',NULL,'na','alternate');
INSERT INTO "exchange_fields" VALUES('20260102800222','4',9,'4. 판매ㆍ공급지역','오세아니아 지역',NULL,'text','alternate');
INSERT INTO "exchange_fields" VALUES('20260102800222','5',10,'시작일','2025-12-31',NULL,'date','rowspan');
INSERT INTO "exchange_fields" VALUES('20260102800222','5',11,'종료일','2028-09-15',NULL,'date','rowspan');
INSERT INTO "exchange_fields" VALUES('20260102800222','6',12,'계약금ㆍ선급금 유무','유',NULL,'text','rowspan');
INSERT INTO "exchange_fields" VALUES('20260102800222','6',13,'대금지급 조건 등','공사진척에 따른 수금',NULL,'text','rowspan');
INSERT INTO "exchange_fields" VALUES('20260102800222','7',14,'7. 계약(수주)일자','2025-12-31',NULL,'date','alternate');
INSERT INTO "exchange_fields" VALUES('20260102800222','8',15,'유보사유','-',NULL,'na','rowspan');
INSERT INTO "exchange_fields" VALUES('20260102800222','8',16,'유보기한','-',NULL,'na','rowspan');
INSERT INTO "exchange_fields" VALUES('20260102800222','9',18,'9. 기타 투자판단과 관련한 중요사항','1. 상기 2항의 계약금액은 계약일의 매매기준환율(@1,434.9원/$)을 적용했으며,

계약금액과 최근매출액은 억원 미만에서 반올림했습니다.

2. 상기 2항의 최근매출액은 ''24년 연결재무제표 기준입니다.

3. 상기 5항의 계약 종료일은 인도일 기준이며, 공사 진행 상황에 따라 변동될 수 있습니다.',NULL,'text','fullwidth');
INSERT INTO "exchange_fields" VALUES('20260102800222',NULL,19,'※ 관련공시','-',NULL,'na','alternate');
INSERT INTO "exchange_fields" VALUES('20260108800480',NULL,1,'정정일자','2026-01-08',NULL,'date','alternate');
INSERT INTO "exchange_fields" VALUES('20260108800480','1',2,'1. 정정관련 공시서류','단일판매ㆍ공급계약 체결',NULL,'text','alternate');
INSERT INTO "exchange_fields" VALUES('20260108800480','2',3,'2. 정정관련 공시서류제출일','2025-06-18',NULL,'date','alternate');
INSERT INTO "exchange_fields" VALUES('20260108800480','3',4,'3. 정정사유','계약금액 및 계약기간 변경',NULL,'text','alternate');
INSERT INTO "exchange_fields" VALUES('20260108800480','4',7,'정정항목','2. 계약내역 - 계약금액(원)',NULL,'text','matrix');
INSERT INTO "exchange_fields" VALUES('20260108800480','4',7,'정정전','310,731,797,530',310731797530.0,'numeric','matrix');
INSERT INTO "exchange_fields" VALUES('20260108800480','4',7,'정정후','359,775,039,360',359775039360.0,'numeric','matrix');
INSERT INTO "exchange_fields" VALUES('20260108800480','4',8,'정정항목','2. 계약내역 - 매출액대비(%)',NULL,'text','matrix');
INSERT INTO "exchange_fields" VALUES('20260108800480','4',8,'정정전','7.23',7.23,'numeric','matrix');
INSERT INTO "exchange_fields" VALUES('20260108800480','4',8,'정정후','8.37',8.37,'numeric','matrix');
INSERT INTO "exchange_fields" VALUES('20260108800480','4',9,'정정항목','5. 계약기간 - 종료일',NULL,'text','matrix');
INSERT INTO "exchange_fields" VALUES('20260108800480','4',9,'정정전','2030-10-30',NULL,'date','matrix');
INSERT INTO "exchange_fields" VALUES('20260108800480','4',9,'정정후','2032-01-30',NULL,'date','matrix');
INSERT INTO "exchange_fields" VALUES('20260108800480','4',10,'정정항목','9. 기타 투자판단과 관련한
중요사항',NULL,'text','matrix');
INSERT INTO "exchange_fields" VALUES('20260108800480','4',10,'정정전','(...)

- 본 계약에 포함되었으나 아직 발효되지 않은 옵션품목은 2025년 추가 발효 예정임.

- 상기 2. 계약내역의 계약금액은 부가가치세를 제외한 금액으로 NOK 2,375,807,000을 계약체결일(7/5일) 매매기준율(1NOK = 130.79원)을 적용하여 환산한 금액임.

(...)',NULL,'text','matrix');
INSERT INTO "exchange_fields" VALUES('20260108800480','4',10,'정정후','(...)

- 상기 2. 계약내역의 계약금액은 부가가치세를 제외한 금액으로 NOK 2,750,784,000을 계약체결일(7/5일) 매매기준율(1NOK = 130.79원)을 적용하여 환산한 금액임.

(...)',NULL,'text','matrix');
INSERT INTO "exchange_fields" VALUES('20260108800480',NULL,11,'정정신고(보고)','-',NULL,'na','fullwidth');
INSERT INTO "exchange_fields" VALUES('20260108800480','1',12,'1. 판매ㆍ공급계약 구분','기타 판매ㆍ공급계약',NULL,'text','alternate');
INSERT INTO "exchange_fields" VALUES('20260108800480','1',13,'- 체결계약명','420kV 변압기 등 공급계약',NULL,'text','alternate');
INSERT INTO "exchange_fields" VALUES('20260108800480','2',14,'계약금액(원)','359,775,039,360',359775039360.0,'numeric','rowspan');
INSERT INTO "exchange_fields" VALUES('20260108800480','2',15,'최근매출액(원)','4,300,571,503,251',4300571503251.0,'numeric','rowspan');
INSERT INTO "exchange_fields" VALUES('20260108800480','2',16,'매출액대비(%)','8.37',8.37,'numeric','rowspan');
INSERT INTO "exchange_fields" VALUES('20260108800480','2',17,'대규모법인여부','해당',NULL,'text','rowspan');
INSERT INTO "exchange_fields" VALUES('20260108800480','3',18,'3. 계약상대','노르웨이 송전청(Statnett SF)',NULL,'text','alternate');
INSERT INTO "exchange_fields" VALUES('20260108800480','3',19,'- 회사와의 관계','-',NULL,'na','alternate');
INSERT INTO "exchange_fields" VALUES('20260108800480','4',20,'4. 판매ㆍ공급지역','노르웨이',NULL,'text','alternate');
INSERT INTO "exchange_fields" VALUES('20260108800480','5',21,'시작일','2024-07-05',NULL,'date','rowspan');
INSERT INTO "exchange_fields" VALUES('20260108800480','5',22,'종료일','2032-01-30',NULL,'date','rowspan');
INSERT INTO "exchange_fields" VALUES('20260108800480','6',23,'계약금ㆍ선급금 유무','유',NULL,'text','rowspan');
INSERT INTO "exchange_fields" VALUES('20260108800480','6',24,'대금지급 조건 등','공급계약 진행에 따른 청구 및 지급',NULL,'text','rowspan');
INSERT INTO "exchange_fields" VALUES('20260108800480','7',25,'7. 계약(수주)일자','2024-07-05',NULL,'date','alternate');
INSERT INTO "exchange_fields" VALUES('20260108800480','8',26,'유보사유','-',NULL,'na','rowspan');
INSERT INTO "exchange_fields" VALUES('20260108800480','8',27,'유보기한','-',NULL,'na','rowspan');
INSERT INTO "exchange_fields" VALUES('20260108800480','9',29,'9. 기타 투자판단과 관련한 중요사항','- 본 계약은 420kV 초고압 변압기를 노르웨이 송전청 Statnett SF에 공급하는 계약임.

- 상기 2. 계약내역의 계약금액은 부가가치세를 제외한 금액으로 NOK 2,750,784,000을

계약체결일(7/5일) 매매기준율(1NOK = 130.79원)을 적용하여 환산한 금액임.

- 상기 2. 계약내역의 최근매출액은 효성중공업(주)의 2023년말 연결재무제표 기준임.

- 상기 계약기간 시작일은 계약 체결일이며, 종료일은 기자재 설치 및 Takeover 완료시점

예상에 따른 추정일임.

- 상기 계약금액 및 계약기간은 진행과정 중 변경될 수 있음.',NULL,'text','fullwidth');
INSERT INTO "exchange_fields" VALUES('20260108800480',NULL,30,'※ 관련공시','-',NULL,'na','alternate');
INSERT INTO "exchange_fields" VALUES('20260316801038','1',1,'1. 판매ㆍ공급계약 해지 구분','공사수주',NULL,'text','alternate');
INSERT INTO "exchange_fields" VALUES('20260316801038','1',2,'- 해지계약명','원유운반선 1척',NULL,'text','alternate');
INSERT INTO "exchange_fields" VALUES('20260316801038','2',3,'해지금액(원)','114,800,000,000',114800000000.0,'numeric','rowspan');
INSERT INTO "exchange_fields" VALUES('20260316801038','2',4,'최근매출액(원)','5,944,700,000,000',5944700000000.0,'numeric','rowspan');
INSERT INTO "exchange_fields" VALUES('20260316801038','2',5,'매출액대비(%)','1.9',1.9,'numeric','rowspan');
INSERT INTO "exchange_fields" VALUES('20260316801038','2',6,'대규모법인여부','해당',NULL,'text','rowspan');
INSERT INTO "exchange_fields" VALUES('20260316801038','3',7,'3. 계약상대','오세아니아 지역 선주',NULL,'text','alternate');
INSERT INTO "exchange_fields" VALUES('20260316801038','3',8,'- 회사와의 관계','-',NULL,'na','alternate');
INSERT INTO "exchange_fields" VALUES('20260316801038','4',9,'시작일','2023-06-02',NULL,'date','rowspan');
INSERT INTO "exchange_fields" VALUES('20260316801038','4',10,'종료일','-',NULL,'na','rowspan');
INSERT INTO "exchange_fields" VALUES('20260316801038','5',11,'5. 해지 주요사유','선주사의 계약 의무 불이행',NULL,'text','alternate');
INSERT INTO "exchange_fields" VALUES('20260316801038','6',12,'6. 해지일자','2026-03-14',NULL,'date','alternate');
INSERT INTO "exchange_fields" VALUES('20260316801038','7',13,'유보사유','-',NULL,'na','rowspan');
INSERT INTO "exchange_fields" VALUES('20260316801038','7',14,'유보기한','-',NULL,'na','rowspan');
INSERT INTO "exchange_fields" VALUES('20260316801038','8',15,'8. 기타 투자판단과 관련한 중요사항','(1) 진행경과

- 2023-06-02, 당사는 원유운반선 2척 수주하여 이를 공시하였습니다.

- 2026-02-03, 기존에 수주한 원유운반선 2척 중 1척에 대해 선주사가 최종 분할금 납입에 실패하여 계약상 당사에게 발생한 계약 해지 권한을 행사함에 따라 정정공시를 실시한 바 있습니다.

- 2026-03-14, 당사는 원유운반선 1척에 대해 최종 분할금 납입에 실패한 선주사에 계약상 당사에게 발생한 계약 해지 권한을 행사하여 계약을 해지하였습니다.

(2) 대응방안

- 당사는 기수취한 선수금 및 해당 선박의 제3자 매각 추진을 통해 확보될 매각 대금으로 선박 건조 비용 및 관련 손해를 보전할 계획으로, 계약 해지에 따른 회사의 재무적 영향은 미미할 전망입니다.

(3) 기타참고사항

- 상기 2항의 해지금액은 계약일의 매매기준환율 (1,320.7원/$)을 적용하였으며, 억원 미만에서 반올림했습니다.

- 상기 2항의 최근 매출액은 2022년말 연결재무제표 기준이며, 억원 미만에서 반올림했습니다.',NULL,'text','alternate');
INSERT INTO "exchange_fields" VALUES('20260316801038',NULL,16,'관련공시','2026-02-03 단일판매ㆍ공급계약체결',NULL,'text','link');
INSERT INTO "exchange_fields" VALUES('20260316801067',NULL,1,'정정일자','2026-03-13',NULL,'date','alternate');
INSERT INTO "exchange_fields" VALUES('20260316801067','1',2,'1. 정정관련 공시서류','단일판매·공급계약 체결',NULL,'text','alternate');
INSERT INTO "exchange_fields" VALUES('20260316801067','2',3,'2. 정정관련 공시서류제출일','2025-11-28',NULL,'date','alternate');
INSERT INTO "exchange_fields" VALUES('20260316801067','3',4,'3. 정정사유','계약금액 변경',NULL,'text','alternate');
INSERT INTO "exchange_fields" VALUES('20260316801067','4',7,'정정항목','2.계약내역-계약금액(원)',NULL,'text','matrix');
INSERT INTO "exchange_fields" VALUES('20260316801067','4',7,'정정전','550,000,000,000',550000000000.0,'numeric','matrix');
INSERT INTO "exchange_fields" VALUES('20260316801067','4',7,'정정후','423,720,000,000',423720000000.0,'numeric','matrix');
INSERT INTO "exchange_fields" VALUES('20260316801067',NULL,8,'정정신고(보고)','-',NULL,'na','fullwidth');
INSERT INTO "exchange_fields" VALUES('20260316801067','1',9,'1. 판매ㆍ공급계약 구분','공사수주',NULL,'text','alternate');
INSERT INTO "exchange_fields" VALUES('20260316801067','1',10,'- 체결계약명','[P4 Ph2(하동)] FAB동 마감공사',NULL,'text','alternate');
INSERT INTO "exchange_fields" VALUES('20260316801067','2',11,'계약금액(원)','423,720,000,000',423720000000.0,'numeric','rowspan');
INSERT INTO "exchange_fields" VALUES('20260316801067','2',12,'최근매출액(원)','5,944,667,452,285',5944667452285.0,'numeric','rowspan');
INSERT INTO "exchange_fields" VALUES('20260316801067','2',13,'매출액대비(%)','7.1',7.1,'numeric','rowspan');
INSERT INTO "exchange_fields" VALUES('20260316801067','2',14,'대규모법인여부','해당',NULL,'text','rowspan');
INSERT INTO "exchange_fields" VALUES('20260316801067','3',15,'3. 계약상대','삼성전자(주)',NULL,'text','alternate');
INSERT INTO "exchange_fields" VALUES('20260316801067','3',16,'- 회사와의 관계','계열회사',NULL,'text','alternate');
INSERT INTO "exchange_fields" VALUES('20260316801067','4',17,'4. 판매ㆍ공급지역','경기도 평택, 대한민국',NULL,'text','alternate');
INSERT INTO "exchange_fields" VALUES('20260316801067','5',18,'시작일','2023-07-15',NULL,'date','rowspan');
INSERT INTO "exchange_fields" VALUES('20260316801067','5',19,'종료일','2027-12-31',NULL,'date','rowspan');
INSERT INTO "exchange_fields" VALUES('20260316801067','6',20,'계약금ㆍ선급금 유무','무',NULL,'text','rowspan');
INSERT INTO "exchange_fields" VALUES('20260316801067','6',21,'대금지급 조건 등','공사진척에 따른 수금',NULL,'text','rowspan');
INSERT INTO "exchange_fields" VALUES('20260316801067','7',22,'7. 계약(수주)일자','2023-12-13',NULL,'date','alternate');
INSERT INTO "exchange_fields" VALUES('20260316801067','8',23,'유보사유','-',NULL,'na','rowspan');
INSERT INTO "exchange_fields" VALUES('20260316801067','8',24,'유보기한','-',NULL,'na','rowspan');
INSERT INTO "exchange_fields" VALUES('20260316801067','9',26,'9. 기타 투자판단과 관련한 중요사항','1. 상기 계약은 2023년 7월 5일 최초 계약을 체결하여 현재 공사 진행 중이며,

1차 변경 계약을 통해 계약금액이 공시기준금액을 초과하여 공시하는 건입니다.
2. 상기 2항의 계약금액은 부가세를 포함한 금액입니다.
3. 상기 2항의 최근매출액은 2022년말 연결재무제표 기준 입니다.
4. 상기 5항의 계약 시작일은 최초 계약 기준이며, 7항의 계약일은 1차 변경 계약일입니다
5. 상기 5항의 계약 종료일은 준공일 기준이며,

공사 진행 상황에 따라 변경될 수 있습니다.',NULL,'text','fullwidth');
INSERT INTO "exchange_fields" VALUES('20260316801067',NULL,27,'※ 관련공시','2023-12-14 단일판매ㆍ공급계약체결
2024-10-24 단일판매ㆍ공급계약체결',NULL,'text','link');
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
COMMIT;
