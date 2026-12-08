from pathlib import Path

from archdiscovery.analyzer.syntax.analyze import analyze_syntax
from archdiscovery.analyzer.syntax.callgraph import _external_kind


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def poco_swagger_project(tmp_path: Path) -> None:
    write(
        tmp_path / "swagger.json",
        '{"paths": {"/api/v1/items": {"get": {"operationId": "get_items", ' '"responses": {}}}}}',
    )
    write(
        tmp_path / "src/routes.hpp",
        "#pragma once\n"
        "inline void add_routes(Router *router) {\n"
        '  router->addRoute("get_items", [](auto &req, auto &matches) {\n'
        "    auto service = ItemService::instance();\n"
        "    return new dashboards::handlers::GetItemsHandler(service);\n"
        "  });\n"
        "}\n",
    )
    write(
        tmp_path / "src/handlers.hpp",
        "#pragma once\n"
        "#include <iostream>\n"
        "#include <memory>\n"
        "#include <Poco/Net/HTTPRequestHandler.h>\n\n"
        "class ItemService;\n"
        "class Notifier;\n"
        "class LocalThing;\n\n"
        "class BaseHandler : public Poco::Net::HTTPRequestHandler {\n"
        "public:\n"
        "  virtual void handleRequestImpl() = 0;\n"
        "};\n\n"
        "class GetItemsHandler : public BaseHandler {\n"
        "  std::shared_ptr<ItemService> _service;\n"
        "  std::shared_ptr<Notifier> _notifier;\n"
        "  std::shared_ptr<LocalThing> _local;\n"
        "public:\n"
        "  void handleRequestImpl() override {\n"
        "    _service->getItems();\n"
        "    _notifier->notify();\n"
        '    _local->sendRequest("local");\n'
        '    std::cout << "SELECT * FROM fake_table";\n'
        "  }\n"
        "};\n",
    )
    write(
        tmp_path / "src/service.hpp",
        "#pragma once\n"
        "#include <memory>\n"
        "#include <string>\n"
        "#include <Poco/Data/PostgreSQL/Connector.h>\n"
        "#include <Poco/Data/Session.h>\n"
        "#include <Poco/Data/SessionPool.h>\n"
        '#include "repository.hpp"\n\n'
        "class ItemService {\n"
        "  std::shared_ptr<Poco::Data::SessionPool> _pool;\n"
        "public:\n"
        "  std::string getItems() {\n"
        "    Poco::Data::Session session = _pool->get();\n"
        "    return select_items(session);\n"
        "  }\n"
        "};\n",
    )
    write(
        tmp_path / "src/repository.hpp",
        "#pragma once\n"
        "#include <string>\n"
        "#include <Poco/Data/Session.h>\n\n"
        "inline std::string select_items(Poco::Data::Session &session) {\n"
        "  std::string result;\n"
        '  session << "SELECT id FROM items", into(result), now;\n'
        "  return result;\n"
        "}\n",
    )
    write(
        tmp_path / "src/notifier.hpp",
        "#pragma once\n"
        "#include <Poco/Net/HTTPClientSession.h>\n"
        "#include <Poco/Net/HTTPRequest.h>\n\n"
        "class Notifier {\n"
        "public:\n"
        "  void notify() {\n"
        '    Poco::Net::HTTPClientSession session("example.com");\n'
        "    Poco::Net::HTTPRequest request(\n"
        '        Poco::Net::HTTPRequest::HTTP_POST, "/api/v1/notify");\n'
        "    session.sendRequest(request);\n"
        "  }\n"
        "};\n\n"
        "class LocalThing {\n"
        "public:\n"
        "  void sendRequest(const std::string &) {}\n"
        "};\n",
    )


def test_poco_swagger_addroute_builds_typed_flows(tmp_path: Path) -> None:
    poco_swagger_project(tmp_path)
    result = analyze_syntax(tmp_path, tmp_path / "syntax.json", languages=["cpp"])

    assert len(result["handlers"]) == 1
    handler = result["handlers"][0]
    assert handler["method"] == "GET"
    assert handler["path"] == "/api/v1/items"
    assert handler["handler"]["class"] == "GetItemsHandler"
    assert handler["handler"]["symbol"] == "handleRequestImpl"
    assert handler["framework"] == "POCO+Swagger"

    flows = [
        item
        for item in result["outbound_calls"]
        if item["input"]["operation"] == "GET /api/v1/items"
    ]
    kinds = {item["output"]["kind"] for item in flows}
    assert {"postgresql", "http"} <= kinds

    sql_flows = [item for item in flows if item["output"]["kind"] == "postgresql"]
    assert any("SELECT id FROM items" in " ".join(item["output"]["targets"]) for item in sql_flows)
    # std::cout << "SELECT ..." — не SQL-шаг Poco::Data.
    assert all("fake_table" not in " ".join(item["output"]["targets"]) for item in sql_flows)

    http_flows = [item for item in flows if item["output"]["kind"] == "http"]
    assert any(item["output"]["callee"].endswith("sendRequest") for item in http_flows)
    # sendRequest у LocalThing не должен становиться HTTP-выходом.
    assert not any(
        "LocalThing" in (step.get("class") or "") for item in flows for step in item["path"]
    )


def test_send_request_requires_http_client_type(tmp_path: Path) -> None:
    call = {
        "callee": "session.sendRequest",
        "urls": [],
        "literals": [],
        "line": 1,
        "file": "x.cpp",
    }
    source = {"imports": ["#include <Poco/Net/HTTPClientSession.h>"]}
    # Имя метода само по себе — не признак HTTP.
    assert _external_kind(call, source, [], {}, None, "postgresql") is None
    # Тип receiver'а — признак.
    assert _external_kind(call, source, [], {}, "HTTPClientSession", "postgresql") == "http"


def test_datasource_domain_names_are_not_database() -> None:
    source = {"imports": ["#include <Poco/Data/Session.h>"]}
    for callee in (
        "service.getDataSourceTypes",
        "metric_datasource_type",
    ):
        call = {"callee": callee, "urls": [], "literals": [], "line": 1, "file": "x.cpp"}
        assert _external_kind(call, source, [], {}, "MetricRegistryService", "postgresql") is None


def test_collection_add_with_array_type_is_not_database() -> None:
    call = {
        "callee": "deduped->add",
        "urls": [],
        "literals": [],
        "line": 1,
        "file": "x.cpp",
    }
    source = {"imports": ["#include <Poco/Data/Session.h>"]}
    assert _external_kind(call, source, [], {}, "Array", "postgresql") is None
