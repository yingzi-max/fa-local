FROM python:3.12-alpine
WORKDIR /app
COPY mock_server.py catalog.json /app/
COPY market /app/market
EXPOSE 18765
CMD ["python", "/app/mock_server.py"]
