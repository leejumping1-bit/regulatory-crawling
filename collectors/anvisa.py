"""ANVISA RDC 751 English reference monitor; not a legal amendment feed."""
import difflib
import hashlib
import io
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit, unquote

import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader

LANDING = 'https://www.gov.br/anvisa/en/regulation-of-products/medical-devices'
FALLBACK = 'https://www.gov.br/anvisa/en/rules-and-regulations/arquivos/rdc-751_2022.pdf/@@download/file'
ALTERNATE = 'https://www.gov.br/anvisa/pt-br/assuntos/produtosparasaude/temas-em-destaque/arquivos/2024/rdc-751-2022-en.pdf/@@download/file'
MAX_BYTES = 15 * 1024 * 1024


def official(url):
    try:
        u = urlsplit(url)
        path = unquote(u.path)
        return (u.scheme == 'https' and u.hostname == 'www.gov.br'
                and u.port in (None, 443) and not u.username and not u.password
                and (path.startswith('/anvisa/en/') or path == urlsplit(ALTERNATE).path) and '%' not in path
                and '\\' not in path and all(part not in ('.', '..') for part in path.split('/')))
    except ValueError:
        return False


def get(url):
    for _ in range(5):
        if not official(url):
            raise ValueError('untrusted source or redirect')
        for attempt in range(3):
            try:
                with requests.get(url, timeout=(15, 45), stream=True, allow_redirects=False, headers={'User-Agent': 'RegulatoryMonitor/1.0'}) as response:
                    if response.status_code in (301, 302, 303, 307, 308):
                        url = urljoin(url, response.headers['Location'])
                        break
                    response.raise_for_status()
                    chunks, size = [], 0
                    for chunk in response.iter_content(65536):
                        size += len(chunk)
                        if size > MAX_BYTES:
                            raise ValueError('response exceeds size limit')
                        chunks.append(chunk)
                    return b''.join(chunks), url
            except (requests.exceptions.SSLError, requests.exceptions.ProxyError):
                raise
            except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as exc:
                if attempt == 2:
                    raise
                print(f'ANVISA transient {type(exc).__name__} at {urlsplit(url).path}; retry {attempt + 1}/2', flush=True)
                time.sleep(attempt + 1)
    raise ValueError('too many redirects')


def fetch_pdf():
    # The linked documents, not a previously reachable URL, establish currency.
    # Include explicitly English references on the Portuguese site, but never
    # follow links outside ANVISA or infer that several versions are equivalent.
    pages, seen, candidates = [LANDING], set(), set()
    try:
        while pages:
            page = pages.pop(0)
            if page in seen:
                continue
            if len(seen) >= 10:
                raise ValueError('discovery page limit reached')
            seen.add(page)
            html, base = get(page)
            for a in BeautifulSoup(html, 'html.parser').select('a[href]'):
                url = urljoin(base, a['href']).split('#')[0]
                label = a.get_text(' ', strip=True)
                identity = label + ' ' + url
                is_pdf = '.pdf' in url.lower()
                is_target = re.search(r'(?:rdc\s*)?751(?:[-_/ ]?2022)?', identity, re.I)
                # A second English-labelled file on the Portuguese ANVISA
                # site is evidence of ambiguity, not permission to ignore it.
                pt_english = (urlsplit(url).scheme == 'https'
                              and urlsplit(url).netloc == 'www.gov.br'
                              and urlsplit(url).path.startswith('/anvisa/pt-br/')
                              and re.search(r'[-_]en\.pdf(?:/@@(?:display|download)(?:-file)?/file)?$', urlsplit(url).path, re.I))
                if is_pdf and is_target and (official(url) or pt_english):
                    url = re.sub(r'/@@(?:display|download)-file/file$', '/@@download/file', url)
                    if url == ALTERNATE.removesuffix('/@@download/file'):
                        url = ALTERNATE
                    candidates.add(url)
                elif not is_pdf and official(url) and re.search(r'\b(?:archive|archives|arquivos|previous versions)\b', label, re.I):
                    if url not in seen and url not in pages:
                        pages.append(url)
        if candidates == {FALLBACK, ALTERNATE}:
            data, final = get(FALLBACK)
            alternate, alternate_final = get(ALTERNATE)
            if final != FALLBACK or alternate_final != ALTERNATE:
                raise ValueError('known reference redirect changed; manual review required')
            if not data.startswith(b'%PDF-') or not alternate.startswith(b'%PDF-'):
                raise ValueError('linked reference is not a PDF')
            extract_pdf(data)
            extract_pdf(alternate)
            if sha(data) != sha(alternate):
                raise ValueError(f'conflict: canonical SHA-256 {sha(data)}, alternate SHA-256 {sha(alternate)}; manual review required')
            return data, final
        if len(candidates) != 1:
            raise ValueError(f'expected one linked English reference, found {len(candidates)}')
        url = next(iter(candidates))
        if url != FALLBACK:
            raise ValueError('canonical link missing; replacement requires manual review')
        data, final = get(url)
        if final != FALLBACK:
            raise ValueError('canonical reference redirected; manual review required')
        if not data.startswith(b'%PDF-'):
            raise ValueError('linked reference is not a PDF')
        extract_pdf(data)
        return data, final
    except Exception as exc:
        raise RuntimeError('official reference discovery failed; manual review required: ' + str(exc)) from exc


def extract_pdf(data):
    reader = PdfReader(io.BytesIO(data), strict=False)
    if len(reader.pages) > 500:
        raise ValueError('too many PDF pages')
    text = '\n'.join(page.extract_text() or '' for page in reader.pages)
    if len(text) < 1000 or not re.search(r'RDC\s*(?:no\.?\s*)?751', text, re.I):
        raise ValueError('PDF text or RDC 751 identity not verified')
    if not re.search(r'\bmedical devices\b', text, re.I) or not re.search(r'\bresolution\b', text, re.I):
        raise ValueError('English reference identity not verified')
    return text


def normalized(text):
    return re.sub(r'\s+', ' ', text).strip()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    tmp.replace(path)


def collect(directory, fetch=fetch_pdf, extract=extract_pdf):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    state_path = directory / 'state.json'
    now = datetime.now(timezone.utc).isoformat()
    try:
        state = json.loads(state_path.read_text(encoding='utf-8')) if state_path.exists() else {}
        previous = None
        if state:
            if not isinstance(state.get('current'), str) or not re.fullmatch(r'[0-9a-f]{64}', state['current']):
                raise ValueError('invalid baseline hash')
            previous = json.loads((directory / 'versions' / (state['current'] + '.json')).read_text(encoding='utf-8'))
            if sha(normalized(previous['text']).encode()) != state['current']:
                raise ValueError('saved baseline integrity failure')
        pdf, url = fetch()
        if not official(url):
            raise ValueError('untrusted PDF URL')
        text = normalized(extract(pdf))
        if not text:
            raise ValueError('empty extraction')
        text_hash, pdf_hash = sha(text.encode()), sha(pdf)
        current = {'text': text, 'text_sha256': text_hash, 'pdf_sha256': pdf_hash, 'url': url, 'collected_at': now}
        old_hash = state.get('current')
        outcome = 'baseline' if previous is None else ('unchanged' if text_hash == old_hash else 'candidate')
        comparison = state.get('comparison')
        if outcome == 'candidate':
            old_words, new_words = previous['text'].split(), text.split()
            matcher = difflib.SequenceMatcher(None, old_words, new_words, autojunk=False)
            snippets = []
            changes = [op for op in matcher.get_opcodes() if op[0] != 'equal']
            for _, i, j, k, l in changes[:5]:
                before = ' '.join(old_words[max(0, i-12):min(len(old_words), j+12)])
                after = ' '.join(new_words[max(0, k-12):min(len(new_words), l+12)])
                snippets.append({'before': before[:1600], 'after': after[:1600],
                                 'before_truncated': len(before) > 1600, 'after_truncated': len(after) > 1600})
            comparison = {'before': snippets[0]['before'], 'after': snippets[0]['after'], 'snippets': snippets,
                          'excerpt': True, 'total_changes': len(changes), 'omitted_changes': max(0, len(changes)-len(snippets)),
                          'location': 'normalized text; page/section not available',
                          'previous': old_hash, 'current': text_hash, 'detected_at': now}
        if outcome != 'unchanged':
            versions = directory / 'versions'
            versions.mkdir(exist_ok=True)
            (versions / (pdf_hash + '.pdf')).write_bytes(pdf)
            write_json(versions / (text_hash + '.json'), current)
        else:
            # Retain the actual byte version even if only PDF metadata changed.
            (directory / 'versions' / (pdf_hash + '.pdf')).write_bytes(pdf)
        newstate = {'schema_version': 1, 'current': text_hash, 'previous': old_hash if outcome == 'candidate' else state.get('previous'), 'comparison': comparison, 'last_pdf_sha256': pdf_hash, 'url': url}
        row = {'search_month': comparison['detected_at'][:7] if comparison else '2022-09', 'publish_date': '', 'original_issue_date': '2022-09-15', 'effective_date': '2023-03-01', 'publisher': 'ANVISA (Brazil)', 'doc_no': 'RDC 751/2022', 'title': 'RDC 751/2022 — Medical Devices (English reference)', 'scope': '의료기기', 'manufacturer_obligation': '', 'url': url, 'summary': '브라질 의료기기의 위험분류, 신고·허가, 표시 및 사용설명서 요건에 관한 영문 참고자료입니다. 원 규정은 2022-09-15 제정, 원래 시행일은 2023-03-01입니다. 영문 파일의 게시·수정일이나 이후 법령 개정일을 뜻하지 않습니다. 영문본 변경은 법령 개정의 증거가 아니며, 영문본이 변하지 않아도 법령은 개정될 수 있습니다.', 'anvisa_comparison': comparison}
        status = {'schema_version': 1, 'status': 'ok', 'outcome': outcome, 'checked_at': now, 'pdf_sha256': pdf_hash, 'pdf_bytes_changed': None if previous is None else pdf_hash != state.get('last_pdf_sha256'), 'url': url}
        write_json(directory / 'status.json', status)
        write_json(state_path, newstate)
        return {'status': outcome, 'row': row, 'status_data': status}
    except Exception as exc:
        status = {'schema_version': 1, 'status': 'error', 'checked_at': now, 'error': str(exc)[:500]}
        write_json(directory / 'status.json', status)
        return {'status': 'error', 'status_data': status}
