FROM python:3.13-slim
WORKDIR /app
COPY bot.py .
USER nobody
EXPOSE 8080
CMD ["python", "-u", "bot.py"]
