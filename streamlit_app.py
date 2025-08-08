# streamlit_app.py
import streamlit as st
import fitz  # PyMuPDF
import re
import io
import zipfile
from datetime import datetime

st.set_page_config(page_title="PDF Price Updater", layout="wide")
st.title("PDF — пересчёт цен с сохранением стиля")

st.markdown(
    """
Загрузите один или несколько PDF-счётов. Приложение найдёт цены (формат `12 653,68` / `1253,68` / `1 000,00`),
умножит на указанный процент и перезапишет числа **в тех же местах**, сохранив оформление.
"""
)

uploaded_files = st.file_uploader("Загрузите PDF (можно несколько)", type=["pdf"], accept_multiple_files=True)
percent = st.number_input("Увеличить цены на (в процентах):", min_value=0.0, value=15.0, step=1.0)
process_button = st.button("Запустить обработку")
st.info("Внимание: для отсканированных PDF (картинки) потребуется OCR — опция в следующей версии.")

# Регулярка для поиска цен: допускает пробел-разделитель тысяч и запятую как разделитель копеек
PRICE_RE = re.compile(r'(?:(?:\d{1,3}(?: \d{3})+)|\d+),\d{2}')

def format_rub(val):
    # val — float
    # Вернёт строку с пробелом как разделителем тысяч и запятой как десятичным разделителем, две цифры
    s = f"{val:,.2f}"          # 12,653.68 (comma thousands, dot decimal) in en
    s = s.replace(",", "X").replace(".", ",").replace("X", " ")
    return s

def find_price_spans(words):
    """
    words: list of word entries from page.get_text('words')
    Возвращает список (start_idx, end_idx, text) где скользящее окно слов образует цену по PRICE_RE.
    """
    spans = []
    n = len(words)
    # words entries: (x0, y0, x1, y1, "word", block_no, line_no, word_no)
    text_words = [w[4] for w in words]
    for i in range(n):
        # попробуем окна до длины 4 слов (обычно цена — 1 или 2 слова: "12 653,68")
        combined = text_words[i]
        for j in range(i, min(i+4, n)):
            if j > i:
                combined += " " + text_words[j]
            if PRICE_RE.search(combined):
                spans.append((i, j, combined))
    return spans

def process_pdf_bytes(pdf_bytes, koeff):
    """Возвращает (output_bytes, info_text)"""
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    changed = 0
    for page in doc:
        words = page.get_text("words")  # список слов с координатами
        if not words:
            continue
        spans = find_price_spans(words)
        # Чтобы не дублировать изменение одной и той же областьи, соберём использованные индексы
        used_indices = set()
        for start, end, text in spans:
            # пропускаем если пересекается с ранее изменённой областью
            if any(idx in used_indices for idx in range(start, end+1)):
                continue
            # собираем bbox объединяя слова от start до end
            x0 = min(w[0] for w in words[start:end+1])
            y0 = min(w[1] for w in words[start:end+1])
            x1 = max(w[2] for w in words[start:end+1])
            y1 = max(w[3] for w in words[start:end+1])
            rect = fitz.Rect(x0, y0, x1, y1)

            # оригинальный текст (as found)
            orig_text = " ".join(w[4] for w in words[start:end+1])
            # извлечь цифры и привести к float
            numeric = re.search(r'[\d \.]+,\d{2}', orig_text)
            if not numeric:
                continue
            num_str = numeric.group(0).replace(" ", "").replace(".", "").replace(",", ".")
            try:
                price = float(num_str)
            except Exception:
                continue

            new_price = round(price * koeff, 2)
            new_text = format_rub(new_price)

            # Попросту: закрываем (закрашиваем) старый текст белым прямоугольником, затем пишем новый текст поверх.
            # Цвет заливки можно менять (нажатие). Используем режим blend=0 для "замазки".
            page.draw_rect(rect, color=(1,1,1), fill=(1,1,1))  # белый залив
            # Подбираем размер шрифта по высоте rect:
            font_size = rect.height * 0.8
            # Вставляем текст в ту же коробку, выравнивание по центру вертикально/по правому краю (чаще цены справа)
            # чтобы приблизительно совпадало с оригиналом:
            page.insert_textbox(rect, new_text,
                                fontname="helv", fontsize=font_size,
                                align=2)  # align=2 -> right
            changed += 1
            for idx in range(start, end+1):
                used_indices.add(idx)

    out = io.BytesIO()
    doc.save(out)
    doc.close()
    out.seek(0)
    return out.read(), changed

if process_button:
    if not uploaded_files:
        st.error("Пожалуйста, загрузите хотя бы один PDF.")
    else:
        st.info("Обработка... подождите, пожалуйста.")
        koeff = 1 + percent / 100.0
        results = []
        total_changed = 0
        for f in uploaded_files:
            name = f.name
            pdf_bytes = f.read()
            try:
                out_bytes, changed = process_pdf_bytes(pdf_bytes, koeff)
                total_changed += changed
                results.append((name, out_bytes, changed))
            except Exception as e:
                st.error(f"Ошибка при обработке {name}: {e}")

        # Если несколько файлов — упакуем в ZIP
        if len(results) == 1:
            name, out_bytes, changed = results[0]
            st.success(f"Готово — изменено полей: {changed}")
            st.download_button("Скачать обработанный PDF", data=out_bytes, file_name=f"updated_{name}", mime="application/pdf")
        else:
            zip_buf = io.BytesIO()
            with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as z:
                for name, out_bytes, changed in results:
                    z.writestr(f"updated_{name}", out_bytes)
            zip_buf.seek(0)
            st.success(f"Готово — всего изменённых полей: {total_changed}. Скачайте ZIP с готовыми файлами.")
            st.download_button("Скачать ZIP с обработанными PDF", data=zip_buf, file_name=f"updated_pdfs_{datetime.now().strftime('%Y%m%d_%H%M')}.zip", mime="application/zip")
