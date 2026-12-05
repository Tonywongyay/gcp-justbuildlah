FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY retro_browser ./retro_browser
COPY static ./static
COPY run_2005_browser.py .

RUN mkdir -p /app/data

ENV HOST=0.0.0.0
ENV PORT=2005
EXPOSE 2005

CMD ["python", "run_2005_browser.py", "--no-open"]
