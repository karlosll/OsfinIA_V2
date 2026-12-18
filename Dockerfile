# --- 1) CSS con Tailwind y htmx ---------------------------------------------
FROM node:22-alpine AS assets
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY assets ./assets
COPY templates ./templates
COPY osfin ./osfin
COPY static ./static
RUN npm run vendor && npm run build:css

# --- 2) Aplicación Django ---------------------------------------------------
FROM python:3.13-slim AS app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
RUN useradd --create-home --uid 1000 osfin
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
COPY --from=assets /app/static ./static
RUN SECRET_KEY=build DEBUG=true python manage.py collectstatic --noinput \
    && mkdir -p /app/media && chown -R osfin:osfin /app/media /app/staticfiles \
    && chmod +x scripts/*.sh
USER osfin
EXPOSE 8000
ENTRYPOINT ["scripts/entrypoint.sh"]
CMD ["web"]
