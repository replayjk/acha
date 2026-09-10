import os
import hashlib
import hmac
import secrets
import sqlite3
from datetime import datetime
from fastapi import FastAPI, Request, Form, UploadFile, File, HTTPException
from fastapi.responses import RedirectResponse, HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.templating import Jinja2Templates
from dotenv import load_dotenv
import openai
from fpdf import FPDF
import requests
from PIL import Image
import io

load_dotenv()

# 환경변수 확인 및 설정
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
if not OPENAI_API_KEY:
    print("OPENAI_API_KEY가 설정되지 않았습니다.")
else:
    print("OPENAI_API_KEY가 설정되었습니다.")

openai.api_key = OPENAI_API_KEY

def format_korean_datetime(value: str):
    try:
        parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M")
        minute = f" {parsed.minute}분" if parsed.minute else ""
        return f"{parsed.year}년 {parsed.month}월 {parsed.day}일 {parsed.hour}시{minute}"
    except (TypeError, ValueError):
        return value.replace("T", " ") if value else value

# API Key 검증 함수 (openai 1.x 방식)
def validate_api_key():
    try:
        if not OPENAI_API_KEY:
            return False, "API Key가 설정되지 않았습니다."
        response = openai.chat.completions.create(
            model="gpt-3.5-turbo",
            messages=[{"role": "user", "content": "test"}],
            max_tokens=5
        )
        return True, "API Key가 유효합니다."
    except openai.AuthenticationError:
        return False, "API Key가 유효하지 않습니다."
    except Exception as e:
        return False, f"API Key 검증 중 오류 발생: {str(e)}"

# 실제 API 검증은 보고서 미리보기 요청 시 수행합니다.

app = FastAPI()
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "kotsa")
SESSION_SECRET = os.getenv("ADMIN_SESSION_SECRET", OPENAI_API_KEY or "kotsa-local-session")

def admin_token():
    return hmac.new(SESSION_SECRET.encode(), ADMIN_USERNAME.encode(), hashlib.sha256).hexdigest()

def is_admin(request: Request):
    supplied = request.cookies.get("admin_session", "")
    return bool(supplied) and secrets.compare_digest(supplied, admin_token())

# Create necessary directories
os.makedirs("static", exist_ok=True)
os.makedirs("uploads", exist_ok=True)
os.makedirs("pdf_reports", exist_ok=True)
os.makedirs("image_reports", exist_ok=True)

# Static and template settings
app.mount("/static", StaticFiles(directory="static"), name="static")
app.mount("/uploads", StaticFiles(directory="uploads"), name="uploads")
app.mount("/pdf_reports", StaticFiles(directory="pdf_reports"), name="pdf_reports")
app.mount("/image_reports", StaticFiles(directory="image_reports"), name="image_reports")
templates = Jinja2Templates(directory="templates")

# Database initialization
def init_db():
    conn = sqlite3.connect("reports.db")
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS cases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            description TEXT,
            image_path TEXT,
            timestamp TEXT,
            pdf_path TEXT,
            report_image_path TEXT
        )
    ''')
    existing_columns = {row[1] for row in cursor.execute("PRAGMA table_info(cases)")}
    additional_columns = {
        "department": "TEXT", "position": "TEXT", "reporter_name": "TEXT",
        "report_date": "TEXT", "occurred_at": "TEXT", "before_image_path": "TEXT",
        "after_image_path": "TEXT", "case_name": "TEXT", "overview": "TEXT",
        "location": "TEXT", "equipment": "TEXT", "cause": "TEXT",
        "expected_damage": "TEXT", "risk_assessment": "TEXT", "prevention": "TEXT",
        "report_image_path": "TEXT"
    }
    for column, column_type in additional_columns.items():
        if column not in existing_columns:
            cursor.execute(f"ALTER TABLE cases ADD COLUMN {column} {column_type}")
    conn.commit()
    conn.close()
init_db()

# PDF generation function
def generate_pdf(data, timestamp):
    try:
        print("A4 PDF 생성 시작")
        pdf_dir = "pdf_reports"
        os.makedirs(pdf_dir, exist_ok=True)
        pdf_filename = f"{timestamp}.pdf"
        pdf_path = os.path.join(pdf_dir, pdf_filename)

        font_url = "https://github.com/googlefonts/noto-cjk/raw/main/Sans/OTF/SimplifiedChinese/NotoSansCJKsc-Regular.otf"
        font_path = "NotoSansCJKsc-Regular.otf"
        if not os.path.exists(font_path):
            response = requests.get(font_url)
            if response.status_code == 200:
                with open(font_path, "wb") as f:
                    f.write(response.content)
            else:
                print(f"폰트 다운로드 실패: {response.status_code}")
                return None

        pdf = FPDF(format="A4")
        pdf.set_auto_page_break(auto=True, margin=15)
        pdf.add_page()
        pdf.add_font("NotoSansCJK", "", font_path, uni=True)
        pdf.set_font("NotoSansCJK", size=12)

        # 최초 미리보기와 동일한 단일 표 양식
        pdf.set_xy(10, 10)
        pdf.set_font_size(19)
        pdf.cell(190, 12, "아차사고 경험사례", align="C")
        pdf.set_draw_color(70, 86, 94)
        pdf.set_line_width(0.25)

        def table_cell(x, y, w, h, text, label=False, align="L"):
            text = str(text or "-")
            if label:
                pdf.set_fill_color(231, 244, 246)
                pdf.rect(x, y, w, h, "DF")
            else:
                pdf.rect(x, y, w, h)
            size = 9
            if label:
                while size > 5.5:
                    pdf.set_font("NotoSansCJK", size=size)
                    if pdf.get_string_width(text) <= w - 4:
                        break
                    size -= 0.5
                pdf.set_font("NotoSansCJK", size=size)
                pdf.set_xy(x, y)
                pdf.cell(w, h, text, align="C")
                return
            line_height = 4.2
            while size > 6:
                pdf.set_font("NotoSansCJK", size=size)
                lines = pdf.multi_cell(w - 4, line_height, text, dry_run=True, output="LINES")
                if len(lines) * line_height <= h - 2:
                    break
                size -= 0.5
            pdf.set_font("NotoSansCJK", size=size)
            lines = pdf.multi_cell(w - 4, line_height, text, dry_run=True, output="LINES")
            text_height = len(lines) * line_height
            pdf.set_xy(x + 2, y + max(1, (h - text_height) / 2))
            pdf.multi_cell(w - 4, line_height, text, align=align)

        y = 27
        # 작성자 정보: 작성일자/소속, 직책/성명
        for x, w, text, label in [
            (10, 30, "작성일자", True), (40, 70, data["작성일자"], False),
            (110, 30, "소속", True), (140, 60, data["department"], False),
        ]:
            table_cell(x, y, w, 10, text, label, "C")
        y += 10
        for x, w, text, label in [
            (10, 30, "직책", True), (40, 70, data["position"], False),
            (110, 30, "성명", True), (140, 60, data["name"], False),
        ]:
            table_cell(x, y, w, 10, text, label, "C")
        y += 10

        # 사례명과 발생일시는 최초 양식처럼 같은 행에 배치
        pdf.set_font("NotoSansCJK", size=8.5)
        case_lines = pdf.multi_cell(66, 4.2, str(data["사례명"] or "-"), dry_run=True, output="LINES")
        case_row_height = max(11, min(21, len(case_lines) * 4.2 + 3))
        for x, w, text, label in [
            (10, 30, "사례명", True), (40, 70, data["사례명"], False),
            (110, 30, "발생일시", True), (140, 60, data["발생일시"], False),
        ]:
            table_cell(x, y, w, case_row_height, text, label, "C" if label else "L")
        y += case_row_height

        for label, key in [("발생개요", "발생개요"), ("발생장소", "발생장소"),
                           ("설비", "설비"), ("발생원인", "발생원인"),
                           ("예상피해", "예상피해"), ("위험성추정및결정", "위험성추정및결정"),
                           ("재발방지대책", "재발방지대책")]:
            value = str(data[key] or "-")
            pdf.set_font("NotoSansCJK", size=8.5)
            lines = pdf.multi_cell(156, 4.2, value, dry_run=True, output="LINES")
            row_height = max(12, min(25, len(lines) * 4.2 + 4))
            if y + row_height > 274:
                pdf.add_page()
                y = 18
            table_cell(10, y, 30, row_height, label, True, "C")
            table_cell(40, y, 160, row_height, value, False, "L")
            y += row_height

        # 관련사진: 개선 전/후 2열 구조
        photo_height = 58
        if y + 9 + 9 + photo_height > 280:
            pdf.add_page()
            y = 18
        table_cell(10, y, 190, 9, "관련사진", True, "C")
        y += 9
        table_cell(10, y, 95, 9, "개선 전 사진", True, "C")
        table_cell(105, y, 95, 9, "개선 후 사진", True, "C")
        y += 9
        pdf.rect(10, y, 95, photo_height)
        pdf.rect(105, y, 95, photo_height)
        if data["before_image_path"] and os.path.exists(data["before_image_path"].lstrip("/")):
            pdf.image(data["before_image_path"].lstrip("/"), x=13, y=y+3, w=89, h=photo_height-6, keep_aspect_ratio=True)
        if data["after_image_path"] and os.path.exists(data["after_image_path"].lstrip("/")):
            pdf.image(data["after_image_path"].lstrip("/"), x=108, y=y+3, w=89, h=photo_height-6, keep_aspect_ratio=True)

        pdf.output(pdf_path)
        print(f"PDF 생성 완료: {pdf_path}")
        return f"/pdf_reports/{pdf_filename}"
    except Exception as e:
        print(f"PDF 생성 중 예외 발생: {str(e)}")
        return None

def generate_image(data, timestamp):
    # Render에서는 브라우저 드라이버가 필요한 이미지 생성을 사용하지 않습니다.
    return None
    """Legacy implementation retained below for reference."""
    try:
        # 이미지 저장 디렉토리 생성
        img_dir = "image_reports"
        os.makedirs(img_dir, exist_ok=True)
        img_filename = f"{timestamp}.png"
        img_path = os.path.join(img_dir, img_filename)

        # 폰트 다운로드 및 설정
        font_url = "https://github.com/googlefonts/noto-cjk/raw/main/Sans/OTF/Korean/NotoSansCJKkr-Regular.otf"
        font_path = "NotoSansCJKkr-Regular.otf"
        if not os.path.exists(font_path):
            response = requests.get(font_url)
            if response.status_code == 200:
                with open(font_path, "wb") as f:
                    f.write(response.content)
            else:
                print(f"❌ 폰트 다운로드 실패: {response.status_code}")
                return None

        # Chrome 옵션 설정
        chrome_options = Options()
        chrome_options.add_argument('--headless')
        chrome_options.add_argument('--no-sandbox')
        chrome_options.add_argument('--disable-dev-shm-usage')
        chrome_options.add_argument('--window-size=1920,1080')

        # Selenium WebDriver 초기화
        driver = webdriver.Chrome(options=chrome_options)
        
        try:
            # HTML 템플릿 생성
            html_content = f"""
            <html>
            <head>
                <style>
                    @font-face {{
                        font-family: 'Noto Sans KR';
                        src: url('file:///{os.path.abspath(font_path)}') format('opentype');
                    }}
                    body {{ 
                        font-family: 'Noto Sans KR', sans-serif; 
                        padding: 20px;
                        line-height: 1.6;
                    }}
                    table {{ 
                        width: 100%; 
                        border-collapse: collapse; 
                        margin-bottom: 20px;
                    }}
                    th, td {{ 
                        border: 1px solid black; 
                        padding: 8px; 
                        text-align: left;
                        word-break: keep-all;
                    }}
                    th {{ 
                        background-color: #f2f2f2;
                        width: 20%;
                    }}
                    img {{ 
                        max-width: 300px; 
                        max-height: 200px;
                        object-fit: contain;
                    }}
                    h1 {{
                        text-align: center;
                        margin-bottom: 30px;
                        color: #333;
                    }}
                </style>
            </head>
            <body>
                <h1>아차사고 경험사례</h1>
                <table>
                    <tr>
                        <th>작성일자</th><td>{data['작성일자']}</td>
                        <th>소속</th><td>{data['department']}</td>
                    </tr>
                    <tr>
                        <th>직책</th><td>{data['position']}</td>
                        <th>성명</th><td>{data['name']}</td>
                    </tr>
                    <tr><th>사례명</th><td colspan="3">{data['사례명']}</td></tr>
                    <tr><th>발생일시</th><td colspan="3">{data['발생일시']}</td></tr>
                    <tr><th>발생개요</th><td colspan="3">{data['발생개요']}</td></tr>
                    <tr><th>발생장소</th><td colspan="3">{data['발생장소']}</td></tr>
                    <tr><th>설비</th><td colspan="3">{data['설비']}</td></tr>
                    <tr><th>발생원인</th><td colspan="3">{data['발생원인']}</td></tr>
                    <tr><th>예상피해</th><td colspan="3">{data['예상피해']}</td></tr>
                    <tr><th>위험성추정및결정</th><td colspan="3">{data['위험성추정및결정']}</td></tr>
                    <tr><th>재발방지대책</th><td colspan="3">{data['재발방지대책']}</td></tr>
                </table>
                <h2>관련 사진</h2>
                <table>
                    <tr>
                        <th>개선 전 사진</th>
                        <th>개선 후 사진</th>
                    </tr>
                    <tr>
                        <td style="text-align: center;">
                            {'<img src="' + data["before_image_path"].lstrip("/") + '">' if data["before_image_path"] else '(없음)'}
                        </td>
                        <td style="text-align: center;">
                            {'<img src="' + data["after_image_path"].lstrip("/") + '">' if data["after_image_path"] else '(없음)'}
                        </td>
                    </tr>
                </table>
            </body>
            </html>
            """
            
            # HTML 파일 임시 저장
            temp_html = f"temp_{timestamp}.html"
            with open(temp_html, "w", encoding="utf-8") as f:
                f.write(html_content)
            
            # HTML 파일을 로드하고 스크린샷 캡처
            driver.get(f"file:///{os.path.abspath(temp_html)}")
            # 페이지가 완전히 로드될 때까지 잠시 대기
            driver.implicitly_wait(2)
            driver.save_screenshot(img_path)
            
            # 임시 HTML 파일 삭제
            os.remove(temp_html)
            
            return f"/image_reports/{img_filename}"
        finally:
            driver.quit()
            
    except Exception as e:
        print(f"🚨 이미지 생성 중 예외 발생: {str(e)}")
        return None

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    error = request.query_params.get('error')
    error_message = None
    if error == 'generation_failed':
        error_message = "보고서 생성에 실패했습니다. 다시 시도해주세요."
    elif error == 'submission_failed':
        error_message = "제출 처리 중 오류가 발생했습니다. 다시 시도해주세요."
    
    # API Key 상태 확인
    is_valid, message = validate_api_key()
    return templates.TemplateResponse(request, "index.html", {
        "error_message": error_message,
        "api_key_valid": is_valid
    })

@app.get("/list", response_class=HTMLResponse)
async def list_cases(request: Request):
    conn = sqlite3.connect("reports.db")
    cursor = conn.cursor()
    cursor.execute("SELECT id, description, image_path, timestamp, pdf_path, report_image_path FROM cases ORDER BY timestamp DESC")
    cases = cursor.fetchall()
    conn.close()
    return templates.TemplateResponse(request, "list.html", {"cases": cases})

@app.post("/preview", response_class=HTMLResponse)
async def preview_case(request: Request,
    department: str = Form(...),
    position: str = Form(...),
    name: str = Form(...),
    occurred_at: str = Form(...),
    description: str = Form(...),
    before_image: UploadFile = File(None),
    after_image: UploadFile = File(None)):
    try:
        # API Key 검증
        is_valid, message = validate_api_key()
        if not is_valid:
            return templates.TemplateResponse(request, "preview.html", {
                "error": f"OpenAI API Key 검증 실패: {message}"
            })

        # GPT-4를 사용하여 필드 자동 채우기 (openai 1.x 방식)
        print("OpenAI API 호출 중...")
        response = openai.chat.completions.create(
            model="gpt-4",
            messages=[
                {"role": "system", "content": """너는 한국교통안전공단의 아차사고 사례보고서를 작성하는 전문가입니다.
입력된 사실을 바탕으로 기존 공단 보고서처럼 구체적이고 자연스러운 공문서형 문장으로 작성하세요.
문장 종결은 '발생하였음', '위험성을 내포하고 있었음', '판단됨', '예방할 것임'과 같은 보고서체를 사용하세요.
발생개요, 위험성추정및결정, 재발방지대책은 필요한 경우 2~3문장으로 충분히 설명하세요.
입력에 없는 구체적인 인명, 수치, 피해 발생 사실은 임의로 만들지 말고, 예상 가능한 위험은 신중한 표현으로 기술하세요."""},
                {"role": "user", "content": f"발생일시: {format_korean_datetime(occurred_at)}\n사고 내용: {description}\n\n아래 제목을 정확히 유지하여 작성하세요:\n사례명:\n발생개요:\n발생장소:\n설비:\n발생원인:\n예상피해:\n위험성추정및결정:\n재발방지대책:"}
            ],
            max_tokens=700,
            temperature=0.3
        )
        print("OpenAI API 호출 성공")

        generated_text = response.choices[0].message.content.strip()
        sections = {"사례명": "", "발생개요": "", "발생장소": "", "설비": "", "발생원인": "", "예상피해": "", "위험성추정및결정": "", "재발방지대책": ""}
        current_key = None
        for line in generated_text.splitlines():
            stripped = line.strip()
            matched = False
            for key in sections.keys():
                if stripped.startswith(key + ":"):
                    current_key = key
                    sections[key] = stripped[len(key) + 1:].strip()
                    matched = True
                    break
            if not matched and current_key and stripped:
                sections[current_key] = f"{sections[current_key]} {stripped}".strip()

        # 이미지 처리
        before_image_path = ""
        after_image_path = ""
        timestamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
        upload_dir = "uploads"
        os.makedirs(upload_dir, exist_ok=True)
        if before_image is not None and before_image.filename != "":
            before_file_ext = before_image.filename.split(".")[-1]
            before_file_name = f"before_{timestamp}.{before_file_ext}"
            before_file_path = os.path.join(upload_dir, before_file_name)
            with open(before_file_path, "wb") as f:
                f.write(await before_image.read())
            before_image_path = f"/uploads/{before_file_name}"
        if after_image is not None and after_image.filename != "":
            after_file_ext = after_image.filename.split(".")[-1]
            after_file_name = f"after_{timestamp}.{after_file_ext}"
            after_file_path = os.path.join(upload_dir, after_file_name)
            with open(after_file_path, "wb") as f:
                f.write(await after_image.read())
            after_image_path = f"/uploads/{after_file_name}"

        # 오늘 날짜를 작성일자로 자동 입력
        today_str = datetime.now().strftime("%Y.%m.%d")

        return templates.TemplateResponse(request, "preview.html", {
            "department": department,
            "position": position,
            "name": name,
            "작성일자": today_str,
            "발생일시": format_korean_datetime(occurred_at),
            "description": description,
            "before_image_path": before_image_path,
            "after_image_path": after_image_path,
            **sections
        })

    except Exception as e:
        print(f"미리보기 생성 중 예외 발생: {str(e)}")
        return templates.TemplateResponse(request, "preview.html", {
            "error": f"미리보기 생성 중 오류가 발생했습니다: {str(e)}"
        })

@app.post("/submit", response_class=RedirectResponse)
async def submit_case(
    department: str = Form(...),
    position: str = Form(...),
    name: str = Form(...),
    작성일자: str = Form(...),
    description: str = Form(...),
    before_image_path: str = Form(""),
    after_image_path: str = Form(""),
    사례명: str = Form(...),
    발생일시: str = Form(...),
    발생개요: str = Form(...),
    발생장소: str = Form(...),
    설비: str = Form(...),
    발생원인: str = Form(...),
    예상피해: str = Form(...),
    위험성추정및결정: str = Form(...),
    재발방지대책: str = Form(...)):
    try:
        timestamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
        data = {
            "department": department,
            "position": position,
            "name": name,
            "작성일자": 작성일자,
            "description": description,
            "before_image_path": before_image_path,
            "after_image_path": after_image_path,
            "사례명": 사례명,
            "발생일시": 발생일시,
            "발생개요": 발생개요,
            "발생장소": 발생장소,
            "설비": 설비,
            "발생원인": 발생원인,
            "예상피해": 예상피해,
            "위험성추정및결정": 위험성추정및결정,
            "재발방지대책": 재발방지대책
        }
        
        # PDF 생성
        pdf_path = generate_pdf(data, timestamp)
        
        # 최종 제출에서는 PDF만 생성합니다. Selenium 이미지 생성은 Render의
        # 요청 제한 시간을 초과해 502를 유발할 수 있으므로 실행하지 않습니다.
        img_path = None

        if pdf_path is None:
            return RedirectResponse(url="/?error=generation_failed", status_code=303)

        # 데이터베이스 저장
        conn = sqlite3.connect("reports.db")
        cursor = conn.cursor()
        cursor.execute('''INSERT INTO cases (
            description, image_path, timestamp, pdf_path, department, position,
            reporter_name, report_date, occurred_at, before_image_path, after_image_path,
            case_name, overview, location, equipment, cause, expected_damage,
            risk_assessment, prevention, report_image_path
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
            (description, before_image_path, timestamp, pdf_path, department, position,
             name, 작성일자, 발생일시, before_image_path, after_image_path, 사례명,
             발생개요, 발생장소, 설비, 발생원인, 예상피해, 위험성추정및결정,
             재발방지대책, img_path))
        conn.commit()
        conn.close()

        return RedirectResponse(url=f"/download/{os.path.basename(pdf_path)}", status_code=303)
    except Exception as e:
        print(f"제출 처리 중 예외 발생: {str(e)}")
        return RedirectResponse(url="/?error=submission_failed", status_code=303)

@app.get("/admin", response_class=HTMLResponse)
async def admin_cases(request: Request):
    if not is_admin(request):
        return RedirectResponse(url="/admin/login", status_code=303)
    conn = sqlite3.connect("reports.db")
    conn.row_factory = sqlite3.Row
    cases = conn.execute("SELECT * FROM cases ORDER BY id DESC").fetchall()
    conn.close()
    return templates.TemplateResponse(request, "admin.html", {"cases": cases, "admin_user": ADMIN_USERNAME})

@app.get("/admin/login", response_class=HTMLResponse)
async def admin_login_page(request: Request):
    if is_admin(request):
        return RedirectResponse(url="/admin", status_code=303)
    return templates.TemplateResponse(request, "admin_login.html", {"error": None})

@app.post("/admin/login", response_class=HTMLResponse)
async def admin_login(request: Request, username: str = Form(...), password: str = Form(...)):
    valid_user = secrets.compare_digest(username, ADMIN_USERNAME)
    valid_password = secrets.compare_digest(password, ADMIN_PASSWORD)
    if not (valid_user and valid_password):
        return templates.TemplateResponse(
            request, "admin_login.html", {"error": "아이디 또는 비밀번호가 올바르지 않습니다."}, status_code=401
        )
    response = RedirectResponse(url="/admin", status_code=303)
    response.set_cookie("admin_session", admin_token(), httponly=True, samesite="lax", max_age=28800)
    return response

@app.get("/admin/logout")
async def admin_logout():
    response = RedirectResponse(url="/admin/login", status_code=303)
    response.delete_cookie("admin_session")
    return response

@app.get("/download/{filename}")
async def download_pdf(filename: str):
    safe_filename = os.path.basename(filename)
    if filename != safe_filename or not safe_filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="올바르지 않은 파일명입니다.")
    file_path = os.path.join("pdf_reports", safe_filename)
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="PDF 파일을 찾을 수 없습니다.")
    return FileResponse(file_path, media_type="application/pdf", filename=safe_filename)
