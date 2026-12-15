FROM python:3.12-alpine
WORKDIR /app
COPY app.py .
RUN mkdir -p /data && chown -R 1000:1000 /app /data
USER 1000:1000
EXPOSE 8000
CMD ["python", "app.py"]
