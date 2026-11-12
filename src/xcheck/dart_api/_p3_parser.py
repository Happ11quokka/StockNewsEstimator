"""거래소공시(KRX HTML) 라벨-값 파서 — 해커톤 파이프라인에서 복사.

출처: /Users/imdonghyeon/disclosure-news-research/mirae_ai_hackathon (별도 git 레포)
      commit 18617b1bbf4e13a317d91e5f7674c67d6100a2ca
      - pipeline/parsers/p3_exchange.py: cell_text, to_num, classify, Cell, build_grid,
        item_of, parse_doc (기존 DB exchange_fields 를 만든 코드, 로직 그대로)
      - pipeline/parsers/p6_corrections_chain.py: parse_date_lenient, classify ->
        correction_value_kind (기존 DB correction_items.value_kind 를 만든 코드)
기존 DB 와 같은 값을 내야 하므로 로직은 고치지 않는다. 바꾼 것은 파일 입출력 제거와 이름 두 개뿐이다.
"""
# ruff: noqa
import collections
import html as _html
import re

NA_TOKENS = {'', '-', '--', '–', '—', 'ㅡ', '.', 'N/A', 'n/a', '해당사항없음', '해당사항 없음'}


def cell_text(frag):
    """셀 안쪽 HTML -> 텍스트. <br>은 개행으로 보존(서술형 값의 줄 구조가 의미를 갖는다)."""
    s = re.sub(r'<br\b[^>]*>', '\n', frag, flags=re.I)
    s = re.sub(r'<!--.*?-->', '', s, flags=re.S)
    s = re.sub(r'<[^>]+>', '', s)
    s = _html.unescape(s)
    s = s.replace(' ', ' ').replace('　', ' ')
    s = re.sub(r'[ \t\r\f\v]+', ' ', s)
    s = re.sub(r' *\n *', '\n', s)
    s = re.sub(r'\n{3,}', '\n\n', s)
    return s.strip()


NUM_RE = re.compile(r'^-?\d{1,3}(,\d{3})*(\.\d+)?$|^-?\d+(\.\d+)?$')


def to_num(v):
    if v is None:
        return None
    t = re.sub(r'[,\s 　]', '', str(v))
    if re.fullmatch(r'-?\d+(\.\d+)?', t):
        try:
            return float(t)
        except ValueError:
            return None
    return None


DATE_RE = re.compile(r'^\d{4}[-./]\d{1,2}[-./]\d{1,2}$')
DATE_KR_RE = re.compile(r'^\d{4}년\s*\d{1,2}월\s*\d{1,2}일$')
YM_RE = re.compile(r'^\d{4}[-./]\d{1,2}$')
CURRENCY_RE = re.compile(r'(USD|US\$|EUR|JPY|CNY|GBP|AUD|CAD|CHF|HKD|SGD|VND|INR|RUB|'
                         r'BRL|MXN|IDR|TWD|THB|PLN|TRY|AED|SAR|ZAR|NOK|SEK|DKK|CZK|HUF|'
                         r'\$|€|£|￥|¥|위안|엔화|달러|유로)', re.I)


def classify(v):
    t = (v or '').strip()
    if t in NA_TOKENS:
        return 'na'
    if t == '비공개' or t in ('비공개(경영상 비밀유지)',):
        return 'undisclosed'
    if DATE_RE.match(t) or DATE_KR_RE.match(t):
        return 'date'
    if to_num(t) is not None:
        return 'numeric'
    return 'text'


# ---------------------------------------------------------------- grid
class Cell(object):
    __slots__ = ('text', 'is_input', 'has_link', 'rs', 'cs', 'r0', 'c0', 'raw')

    def __init__(self, text, is_input, has_link, rs, cs, r0, c0, raw):
        self.text = text
        self.is_input = is_input
        self.has_link = has_link
        self.rs = rs
        self.cs = cs
        self.r0 = r0
        self.c0 = c0
        self.raw = raw

    @property
    def is_value(self):
        return self.is_input or self.has_link


SPAN_CLASS_RE = re.compile(r'<span[^>]*class="([^"]*)"', re.I)
TD_RE = re.compile(r'<t[dh]([^>]*)>(.*?)</t[dh]>', re.S | re.I)
TR_RE = re.compile(r'<tr[^>]*>(.*?)</tr>', re.S | re.I)
TABLE_RE = re.compile(r'<table([^>]*)>(.*?)</table>', re.S | re.I)


def _attr(attrs, name):
    m = re.search(name + r'\s*=\s*"([^"]*)"', attrs, re.I)
    return m.group(1) if m else None


def build_grid(table_body):
    """rowspan/colspan을 반영한 격자. 반환: (rows, ncols) — rows[i] = 그 행에 보이는 Cell 리스트."""
    occupied = {}
    r = 0
    for rowhtml in TR_RE.findall(table_body):
        c = 0
        for attrs, content in TD_RE.findall(rowhtml):
            while (r, c) in occupied:
                c += 1
            try:
                cs = max(1, int(_attr(attrs, 'colspan') or 1))
            except ValueError:
                cs = 1
            try:
                rs = max(1, int(_attr(attrs, 'rowspan') or 1))
            except ValueError:
                rs = 1
            cls = SPAN_CLASS_RE.search(content)
            is_input = bool(cls and 'xforms_input' in cls.group(1))
            has_link = bool(re.search(r'<a\s[^>]*href=', content, re.I))
            cell = Cell(cell_text(content), is_input, has_link, rs, cs, r, c, content)
            for dr in range(rs):
                for dc in range(cs):
                    occupied[(r + dr, c + dc)] = cell
            c += cs
        r += 1
    nrows = r
    ncols = (max((cc for (_, cc) in occupied), default=-1)) + 1
    rows = []
    for rr in range(nrows):
        seen = []
        for cc in range(ncols):
            cell = occupied.get((rr, cc))
            if cell is not None and (not seen or seen[-1] is not cell):
                seen.append(cell)
        rows.append(seen)
    return rows, ncols


# 섹션 번호는 'N.' 형태만이다. 'N)' 은 하위 항목 번호(예 '2. 주요내용' 밑의 '1) 임상시험명칭')라
# 여기에 걸면 하위행이 상위 항목에서 떨어져 나간다 → 점(.)만 채택하고 'N)' 행은 묶음 라벨을 상속한다.
ITEM_RE = re.compile(r'^\s*(\d{1,2})\s*\.\s*')


def item_of(label):
    if not label:
        return None
    m = ITEM_RE.match(label)
    return m.group(1) if m else None


MATRIX_HEADER_TOKENS = ('정정전', '정정후')


# ---------------------------------------------------------------- doc parse
def parse_doc(rcept_no, htmltext):
    """반환: (fields, links, xform_ids, diag)
    fields: dict(item_no, seq, label, value, value_num, value_kind, extract_mode, table_id)
    """
    fields = []
    links = []
    xform_ids = []
    diag = collections.Counter()

    body = htmltext[htmltext.find('<body>'):] if '<body>' in htmltext else htmltext
    # 앵커는 문서 전체에서 수집(표 밖 앵커가 있어도 놓치지 않는다)
    for m in re.finditer(r'<a\s([^>]*)>(.*?)</a>', body, re.S | re.I):
        attrs, inner = m.group(1), m.group(2)
        href = _attr(attrs, 'href') or ''
        href = _html.unescape(href)
        am = re.search(r'acptno=(\d{10,20})', href)
        if not am:
            diag['anchor_no_acptno'] += 1
            continue
        links.append({'ref_acptno': am.group(1), 'ref_text': cell_text(inner), 'href': href})

    seq = 0
    pos = 0
    caption = None
    for tm in TABLE_RE.finditer(body):
        tattrs, tbody = tm.group(1), tm.group(2)
        # 표 앞의 표 밖 텍스트 = 그 표의 캡션. 라벨 셀이 아예 없는 값(정정신고 비고란 등)의
        # 라벨 폴백으로 쓴다. 빈 구간이면 직전 캡션을 계속 물고 간다.
        pre_lines = [l for l in cell_text(body[pos:tm.start()]).split('\n') if l.strip()]
        if pre_lines:
            caption = pre_lines[-1].strip()
        pos = tm.end()
        table_id = _attr(tattrs, 'id') or ''
        xform_ids.append(table_id)
        rows, ncols = build_grid(tbody)
        pending_fw = None           # 전폭 라벨행에서 대기 중인 라벨
        cur_item = None             # 표 안에서 마지막으로 본 번호 항목
        matrix_cols = None          # 정정 머리표 컬럼 헤더
        for cells in rows:
            seq += 1
            if not cells:
                continue
            vals = [c for c in cells if c.is_value]
            labs = [c for c in cells if not c.is_value]
            full = (len(cells) == 1 and cells[0].cs >= ncols)

            # --- 값이 없는 행 -------------------------------------------------
            if not vals:
                texts = [c.text for c in cells if c.text]
                if len(labs) >= 3 and any(t in MATRIX_HEADER_TOKENS for t in texts):
                    matrix_cols = [c.text for c in cells]
                    diag['matrix_header_rows'] += 1
                    continue
                if full and cells[0].text:
                    pending_fw = cells[0].text
                    it = item_of(pending_fw)
                    if it:
                        cur_item = it
                    diag['fullwidth_label_rows'] += 1
                    continue
                if len(cells) == 1 and cells[0].text:
                    it = item_of(cells[0].text)
                    if it:
                        cur_item = it
                    diag['bare_label_rows'] += 1
                    continue
                diag['label_only_rows'] += 1
                continue

            # --- 정정 3열 행렬 -------------------------------------------------
            if matrix_cols and not labs and len(vals) >= 3:
                names = matrix_cols[:len(vals)]
                base_item = cur_item        # 정정 서식의 '4. 정정사항' 항목번호
                pending_fw = None
                for name, cell in zip(names, vals):
                    fields.append(dict(item_no=base_item, seq=seq, label=name, value=cell.text,
                                       extract_mode='matrix', table_id=table_id))
                diag['matrix_rows'] += 1
                continue

            # --- 전폭 값행 ------------------------------------------------------
            if full and cells[0].is_value:
                cell = cells[0]
                if pending_fw is not None:
                    lab = pending_fw
                    pending_fw = None
                else:
                    lab = caption            # 라벨 셀이 아예 없는 전폭 값(정정신고 비고란)
                    diag['label_from_caption'] += 1
                fields.append(dict(item_no=item_of(lab or '') or cur_item, seq=seq,
                                   label=lab, value=cell.text,
                                   extract_mode='link' if (cell.has_link and not cell.is_input)
                                   else 'fullwidth', table_id=table_id))
                continue

            # --- 일반 행: 왼쪽에서 오른쪽으로 라벨→값 --------------------------
            group_lab = None        # rowspan 묶음 라벨(발생행 포함)
            cur_lab = None
            cur_lab_cell = None
            emitted_here = []
            for cell in cells:
                if not cell.is_value:
                    if cell.rs > 1 or cell.r0 != cells[0].r0 or (
                            cell.rs > 1 and cell.r0 < cells[0].r0):
                        pass
                    if cell.rs > 1:
                        group_lab = cell
                    cur_lab = cell.text or cur_lab
                    cur_lab_cell = cell
                    continue
                # 값 셀
                label = cur_lab
                carried = bool(cur_lab_cell is not None and cur_lab_cell.r0 < cell.r0)
                grouped = bool(group_lab is not None and group_lab is not cur_lab_cell)
                if label is None:
                    if pending_fw is not None:
                        label = pending_fw
                        mode = 'fullwidth'
                        pending_fw = None
                    else:
                        label = caption
                        mode = 'alternate'
                        diag['label_from_caption'] += 1
                        if label is None:
                            diag['value_without_label'] += 1
                else:
                    if carried or grouped:
                        mode = 'rowspan'
                    else:
                        mode = 'alternate'
                if cell.has_link and not cell.is_input:
                    mode = 'link'
                if label is not None and '관련공시' in label:
                    it = None
                else:
                    it = item_of(label or '') or (
                        item_of(group_lab.text) if group_lab is not None else None) or cur_item
                rec = dict(item_no=it, seq=seq, label=label, value=cell.text,
                           extract_mode=mode, table_id=table_id)
                fields.append(rec)
                emitted_here.append(rec)
                cur_lab = None
                cur_lab_cell = None
            # 행 끝에 소비되지 않은 라벨이 남으면(예 '자회사인 [X] 의 주요경영사항신고')
            # 마지막 쌍의 라벨에 이어붙여 무손실 유지
            if cur_lab and emitted_here:
                emitted_here[-1]['label'] = (emitted_here[-1]['label'] or '') + ' __ ' + cur_lab
                diag['trailing_label_merged'] += 1
            elif cur_lab:
                diag['trailing_label_dropped'] += 1
            # 번호 항목 갱신
            for cell in cells:
                if not cell.is_value:
                    it = item_of(cell.text)
                    if it:
                        cur_item = it
    return fields, links, xform_ids, diag


# ---------------------------------------------------------------- p6 (정정 항목 값 종류)
def nsp(s):
    return re.sub(r'[\s 　]', '', s or '')


LENIENT_DATE_RE = re.compile(
    r'(19\d{2}|20\d{2}|21\d{2})\s*[년\.\-/]\s*(\d{1,2})\s*[월년\.\-/]\s*(\d{1,2})\s*(?:일|\.)?')

def parse_date_lenient(text):
    """returns (iso_yyyymmdd, matched_raw) or (None, None)"""
    if not text: return None, None
    m = LENIENT_DATE_RE.search(text)
    if not m: return None, None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (1 <= mo <= 12 and 1 <= d <= 31): return None, m.group(0)
    return '%04d%02d%02d' % (y, mo, d), m.group(0)


POINTER_RE = re.compile(r'^[\(（\[]?\s*주\s*\d+\s*[\)）\]]')

def correction_value_kind(before, after):
    b, a = (before or '').strip(), (after or '').strip()
    if POINTER_RE.match(b) or POINTER_RE.match(a):
        return 'pointer'
    if to_num(b) is not None and to_num(a) is not None:
        return 'numeric'
    db, _ = parse_date_lenient(b); da, _ = parse_date_lenient(a)
    if db and da and len(nsp(b)) <= 12 and len(nsp(a)) <= 12:
        return 'date'
    if b in ('-', '') and a in ('-', ''):
        return 'na'
    return 'text'
