from pathlib import Path

from archdiscovery.analyzer.syntax.analyze import analyze_syntax


def test_poco_routes_and_external_calls(tmp_path: Path) -> None:
    (tmp_path / "main.cpp").write_text(
        "#include <Poco/Net/HTTPRequestHandler.h>\n"
        "class PostgresStore { public: void createUser() {} };\n"
        "class RedisCache { public: void set(const char*, const char*) {} };\n"
        "class RabbitMQProducer { public: void publish(const char*) {} };\n"
        "class ApiHandler : public Poco::Net::HTTPRequestHandler {\n"
        "public:\n"
        "  explicit ApiHandler(PostgresStore& store, RedisCache& cache, RabbitMQProducer& producer)\n"
        "      : store_(store), cache_(cache), producer_(producer) {}\n"
        "  void dispatch(const char* method, const std::vector<std::string>& segments) {\n"
        '    if (method == "POST" && segments.size() == 1 && segments[0] == "users") {\n'
        "      createUser(); return;\n"
        "    }\n"
        "  }\n"
        "  void createUser() {\n"
        "    store_.createUser();\n"
        '    cache_.set("key", "value");\n'
        '    producer_.publish("user.created");\n'
        "  }\n"
        "private:\n"
        "  PostgresStore& store_;\n"
        "  RedisCache& cache_;\n"
        "  RabbitMQProducer& producer_;\n"
        "};\n",
        encoding="utf-8",
    )
    result = analyze_syntax(tmp_path, tmp_path / "syntax.json")

    assert len(result["handlers"]) == 1
    handler = result["handlers"][0]
    assert handler["method"] == "POST"
    assert handler["path"] == "/users"
    assert handler["handler"]["symbol"] == "createUser"
    assert handler["handler"]["language"] == "cpp"

    kinds = {item["output"]["kind"] for item in result["outbound_calls"]}
    assert kinds == {"postgresql", "redis", "rabbitmq"}


def test_poco_factory_routes(tmp_path: Path) -> None:
    (tmp_path / "factory.h").write_text(
        "#include <Poco/Net/HTTPRequestHandlerFactory.h>\n"
        "class UserHandler : public Poco::Net::HTTPRequestHandler {\n"
        "public:\n"
        "  void handleRequest(Poco::Net::HTTPServerRequest&, Poco::Net::HTTPServerResponse&) {}\n"
        "};\n"
        "class PizzaHandler : public Poco::Net::HTTPRequestHandler {\n"
        "public:\n"
        "  void handleRequest(Poco::Net::HTTPServerRequest&, Poco::Net::HTTPServerResponse&) {}\n"
        "};\n"
        "class HTTPRequestFactory : public Poco::Net::HTTPRequestHandlerFactory {\n"
        "public:\n"
        "  Poco::Net::HTTPRequestHandler* createRequestHandler(const Poco::Net::HTTPServerRequest& request) {\n"
        '    if (hasSubstr(request.getURI(), "/user") || hasSubstr(request.getURI(), "/auth"))\n'
        "      return new UserHandler();\n"
        '    if (hasSubstr(request.getURI(), "/order"))\n'
        "      return new PizzaHandler();\n"
        "    return 0;\n"
        "  }\n"
        "};\n",
        encoding="utf-8",
    )
    from archdiscovery.analyzer.syntax.analyze import analyze_syntax

    result = analyze_syntax(tmp_path, tmp_path / "syntax.json")
    routes = {(item["path"], item["handler"]["class"]) for item in result["handlers"]}
    assert ("/user", "UserHandler") in routes
    assert ("/auth", "UserHandler") in routes
    assert ("/order", "PizzaHandler") in routes


def test_poco_amqp_publish_detected(tmp_path: Path) -> None:
    (tmp_path / "main.cpp").write_text(
        "#include <amqpcpp.h>\n"
        "namespace database {\n"
        "class Queue {\n"
        "public:\n"
        "  void send(const std::string& val) {\n"
        '    channel->declareQueue("orders");\n'
        '    channel->publish("", "orders", val);\n'
        "  }\n"
        "  std::unique_ptr<AMQP::Channel> channel;\n"
        "};\n"
        "}\n"
        "class UserHandler : public Poco::Net::HTTPRequestHandler {\n"
        "public:\n"
        "  void handleRequest(Poco::Net::HTTPServerRequest&, Poco::Net::HTTPServerResponse&) {\n"
        "    database::Queue q;\n"
        '    q.send("x");\n'
        "  }\n"
        "};\n"
        "class HTTPRequestFactory : public Poco::Net::HTTPRequestHandlerFactory {\n"
        "public:\n"
        "  Poco::Net::HTTPRequestHandler* createRequestHandler(const Poco::Net::HTTPServerRequest& request) {\n"
        '    if (hasSubstr(request.getURI(), "/order")) return new UserHandler();\n'
        "    return 0;\n"
        "  }\n"
        "};\n",
        encoding="utf-8",
    )
    from archdiscovery.analyzer.syntax.analyze import analyze_syntax

    result = analyze_syntax(tmp_path, tmp_path / "syntax.json")
    kinds = {item["output"]["kind"] for item in result["outbound_calls"]}
    assert "rabbitmq" in kinds


def test_poco_factory_routes_support_qualified_new(tmp_path: Path) -> None:
    (tmp_path / "factory.h").write_text(
        "#include <Poco/Net/HTTPRequestHandlerFactory.h>\n"
        "class UserHandler : public Poco::Net::HTTPRequestHandler {\n"
        "public:\n"
        "  void handleRequest(Poco::Net::HTTPServerRequest&, Poco::Net::HTTPServerResponse&) {}\n"
        "};\n"
        "class HTTPRequestFactory : public Poco::Net::HTTPRequestHandlerFactory {\n"
        "public:\n"
        "  Poco::Net::HTTPRequestHandler* createRequestHandler(\n"
        "      const Poco::Net::HTTPServerRequest& request) {\n"
        '    if (hasSubstr(request.getURI(), "/user")) return new handlers::UserHandler();\n'
        "    return 0;\n"
        "  }\n"
        "};\n",
        encoding="utf-8",
    )
    result = analyze_syntax(tmp_path, tmp_path / "syntax.json")
    routes = {(item["path"], item["handler"]["class"]) for item in result["handlers"]}
    assert ("/user", "UserHandler") in routes
