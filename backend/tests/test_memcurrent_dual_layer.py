from datetime import datetime, timedelta, timezone
import json

from fastapi import FastAPI
import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.database import get_db
from app.db_models import ConversationModel, MemoryModel, MessageModel, UserModel
from app.harness.tools import MemoryToolRegistry
from app.middleware.auth import get_current_user
from app.routers.chatRoutes import chat_router
from app.routers.mcpRoutes import mcp_router
from app.services.api_key_service import create_api_key
from app.services.db_service import db_get_memory_history
from app.services.search_service import hybrid_search_candidates
from app.services.transcript_service import fetch_conversation_window, search_conversation_transcripts
from app.utils.ids import uuid7
from tests.conftest import make_unit_vector


@pytest.fixture
async def transcript(db_session, test_user):
    other_id = uuid7()
    other_user = UserModel(id=other_id, username=other_id.hex, email=f"{other_id}@coherence.test")
    db_session.add(other_user)
    await db_session.flush()
    own = ConversationModel(id=uuid7(), user_id=test_user.id, title="Camping supplies")
    other = ConversationModel(id=uuid7(), user_id=other_id, title="Someone else's campsite")
    db_session.add_all([own, other])
    await db_session.flush()
    now = datetime.now(timezone.utc)
    messages = [
        MessageModel(
            id=uuid7(), conversation_id=own.id, role=role, content=content,
            created_at=now + timedelta(seconds=index),
        )
        for index, (role, content) in enumerate([
            ("user", "I packed the tent."),
            ("assistant", "You still need a vermilion headlamp."),
            ("user", "I'll look in the garage."),
        ])
    ]
    foreign_message = MessageModel(
        id=uuid7(), conversation_id=other.id, role="user", content="I bought two vermilion headlamps.",
    )
    db_session.add_all([*messages, foreign_message])
    await db_session.commit()
    try:
        yield own, other, messages, foreign_message
    finally:
        await db_session.rollback()
        await db_session.delete(other_user)
        await db_session.commit()


async def test_transcript_search_window_and_isolation(transcript, db_session, test_user):
    own, other, messages, foreign = transcript
    hits = await search_conversation_transcripts("vermilion headlamps", test_user.id, db_session)
    assert [hit["message_id"] for hit in hits] == [str(messages[1].id)]
    assert hits[0]["conversation_title"] == own.title and hits[0]["score"] > 0
    result = await fetch_conversation_window(
        own.id, test_user.id, db_session, around_message_id=messages[1].id, window=1,
    )
    assert [item["id"] for item in result["messages"]] == [str(msg.id) for msg in messages]
    with pytest.raises(ValueError, match="Conversation .* not found"):
        await fetch_conversation_window(other.id, test_user.id, db_session)
    with pytest.raises(ValueError, match="Message .* not found"):
        await fetch_conversation_window(own.id, test_user.id, db_session, around_message_id=foreign.id)


async def test_rest_transcript_search(transcript, db_session, test_user):
    own, _, messages, _ = transcript
    app = FastAPI()
    app.include_router(chat_router)
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_current_user] = lambda: test_user

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        endpoint = "/api/chat/transcripts/search"
        response = await client.get(endpoint, params={"query": "vermilion", "limit": 1})
        assert response.status_code == 200
        hits = response.json()
        assert [(hit["conversation_id"], hit["message_id"]) for hit in hits] == [(str(own.id), str(messages[1].id))]
        assert (await client.get(endpoint, params={"query": "vermilion", "limit": 0})).status_code == 422


async def test_mcp_transcript_tools(transcript, db_session, test_user):
    own, other, messages, _ = transcript
    _, read_key = await create_api_key(user_id=test_user.id, name="Read", scopes=["memory:read"], db=db_session)
    _, write_key = await create_api_key(user_id=test_user.id, name="Write", scopes=["memory:write"], db=db_session)
    app = FastAPI()
    app.include_router(mcp_router)
    app.dependency_overrides[get_db] = lambda: db_session

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        async def call(name, arguments, key=read_key):
            response = await client.post(
                "/mcp", headers={"Authorization": f"Bearer {key}"},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}},
            )
            return response.json()

        search = await call("search_conversations", {"query": "vermilion"})
        hits = search["result"]["structuredContent"]["matches"]
        assert [hit["conversation_id"] for hit in hits] == [str(own.id)]
        fetch = await call("fetch_conversation", {
            "conversation_id": str(own.id), "around_message_id": str(messages[1].id), "window": 0,
        })
        assert [msg["id"] for msg in fetch["result"]["structuredContent"]["messages"]] == [str(messages[1].id)]
        assert (await call("fetch_conversation", {"conversation_id": str(other.id)}))["result"]["isError"]
        for name in ("search_conversations", "fetch_conversation"):
            assert (await call(name, {}, key=write_key))["error"]["code"] == -32003


async def test_agentic_transcript_reads_and_online_memory_writes(transcript, db_session, test_user):
    own, other, messages, _ = transcript
    uid = test_user.id
    session_factory = async_sessionmaker(db_session.bind, expire_on_commit=False)
    vector = make_unit_vector(11)

    async def embed(text):
        return vector

    registry = MemoryToolRegistry(user_id=uid, conversation_id=own.id, session_factory=session_factory, embed_fn=embed)
    tool_names = {definition["name"] for definition in registry.openai_tool_definitions()}
    assert {"search_conversations", "fetch_conversation", "save_memory", "update_memory", "archive_memory"} <= tool_names

    output, memories = await registry.execute("search_conversations", {"query": "vermilion"})
    assert not memories
    assert [hit["message_id"] for hit in json.loads(output)["matches"]] == [str(messages[1].id)]
    output, _ = await registry.execute(
        "fetch_conversation", {"conversation_id": str(own.id), "around_message_id": str(messages[1].id)},
    )
    assert json.loads(output)["returned_messages"] == 3

    args = {"content": "Packed the campsite lantern", "memory_category": "event", "tags": ["camping"], "importance_score": 8}
    first, _ = await registry.execute("save_memory", args)
    result = await hybrid_search_candidates("campsite lantern", vector, uid, db_session)
    old = result[0]["memory"]
    old_id = old.id
    assert str(old_id) in first
    assert old.memory_type == "explicit" and old.source == "chat" and old.kind == "episodic"
    assert (await registry.execute("save_memory", args))[0].startswith(f"Memory {old_id} is already saved")

    foreign_registry = MemoryToolRegistry(user_id=other.user_id, session_factory=session_factory, embed_fn=embed)
    output, _ = await foreign_registry.execute("archive_memory", {"memory_id": str(old_id)})
    assert "not found" in output
    output, _ = await foreign_registry.execute("update_memory", {"memory_id": str(old_id), "new_content": "Wrong owner"})
    assert "not found" in output

    output, _ = await registry.execute("update_memory", {
        "memory_id": str(old_id), "new_content": "Packed the campsite headlamp", "tags": [], "importance_score": 9,
    })
    assert output.startswith(f"Updated memory {old_id}")
    await db_session.refresh(old)
    new_id = old.superseded_by_id
    assert new_id is not None and old.valid_to == old.superseded_at
    versions = await db_get_memory_history(new_id, uid, db_session)
    assert [row.content for row in versions] == [args["content"], "Packed the campsite headlamp"]
    assert versions[1].tags == [] and versions[1].importance_score == 9
    active = await hybrid_search_candidates("campsite", vector, uid, db_session)
    assert [item["memory"].id for item in active] == [new_id]
    stale, _ = await registry.execute("update_memory", {"memory_id": str(old_id), "new_content": "Stale correction"})
    assert "was superseded" in stale

    assert (await registry.execute("archive_memory", {"memory_id": str(new_id)}))[0].startswith(f"Archived memory {new_id}")
    new = await db_session.get(MemoryModel, new_id, populate_existing=True)
    assert new.archived_at == new.valid_to and new.valid_to <= datetime.now(timezone.utc)
    assert await hybrid_search_candidates("campsite", vector, uid, db_session) == []
    assert len(await db_get_memory_history(new_id, uid, db_session)) == 2
