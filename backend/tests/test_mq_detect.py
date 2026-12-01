from pathlib import Path

from archdiscovery.analyzer.syntax.analyze import analyze_syntax


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_pika_consumer_detected(tmp_path: Path) -> None:
    write(
        tmp_path / "09_rabbit" / "server.py",
        "import pika\n"
        'connection = pika.BlockingConnection(pika.ConnectionParameters("rabbitmq"))\n'
        "channel = connection.channel()\n"
        "channel.queue_declare(queue='user_queue')\n"
        "channel.basic_consume(queue='user_queue', on_message_callback=print, auto_ack=True)\n"
        "channel.start_consuming()\n",
    )
    result = analyze_syntax(tmp_path, tmp_path / "syntax.json", languages=["python"])
    kinds = {(c["kind"], c["operation"]) for c in result["consumers"]}
    assert ("rabbitmq", "CONSUME user_queue") in kinds
    assert any(item["output"]["kind"] == "rabbitmq" for item in result["outbound_calls"])


def test_kafka_consumer_detected(tmp_path: Path) -> None:
    write(
        tmp_path / "10_kafka" / "server.py",
        "from confluent_kafka import Consumer\n"
        'consumer = Consumer({"bootstrap.servers": "kafka:9092"})\n'
        "consumer.subscribe(['topic_2'])\n"
        "msg = consumer.poll(1.0)\n",
    )
    result = analyze_syntax(tmp_path, tmp_path / "syntax.json", languages=["python"])
    kinds = {(c["kind"], c["operation"]) for c in result["consumers"]}
    assert ("kafka", "CONSUME topic_2") in kinds
    assert any(item["output"]["kind"] == "kafka" for item in result["outbound_calls"])


def test_kafka_producer_flush_is_kafka(tmp_path: Path) -> None:
    write(
        tmp_path / "11_CQRS" / "main.py",
        "from fastapi import FastAPI\n"
        "from confluent_kafka import Producer\n"
        "app = FastAPI()\n"
        "producer = Producer({})\n"
        '@app.post("/users")\n'
        "def create():\n"
        "    producer.produce(topic='t', value='x')\n"
        "    producer.flush()\n",
    )
    result = analyze_syntax(tmp_path, tmp_path / "syntax.json", languages=["python"])
    assert any(item["output"]["kind"] == "kafka" for item in result["outbound_calls"])
    assert not any(
        item["output"]["callee"].endswith(".flush") and item["output"]["kind"] == "database"
        for item in result["outbound_calls"]
    )
