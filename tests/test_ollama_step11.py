"""Comprehensive integration and performance test suite for Ollama with qwen2.5:3b in Aira AI.

Tests:
1. Health and model check (is_available, list_available_models)
2. Single-turn streaming chat generation via OllamaProvider directly
3. Multi-turn conversation through FastAPI endpoint (/api/v1/conversations/{id}/messages)
4. Cancellation mid-stream and partial persistence verification
5. Error handling and offline provider fallback
6. Performance measurement: TTFT, TPS, memory/CPU usage, cancellation latency
"""

import asyncio
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import sys
import time
import httpx
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Ensure repo root and backend directory are in sys.path
repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if repo_root not in sys.path:
    sys.path.insert(0, repo_root)

# Set environment variables for testing with Ollama
os.environ["AIRA_LLM_PROVIDER"] = "ollama"
os.environ["AIRA_OLLAMA_BASE_URL"] = "http://127.0.0.1:11434"
os.environ["AIRA_OLLAMA_MODEL"] = "qwen2.5:3b"

from backend.app.core.config import get_settings
from backend.app.db.base import Base
from backend.app.db.session import get_db
from backend.app.models.conversation import Conversation
from backend.app.models.message import Message
from backend.app.services.ollama import OllamaProvider
from backend.app.services.provider import (
    get_llm_provider,
    set_llm_provider,
    GenerationChunk,
    ProviderConnectionError,
    ProviderTimeoutError,
)
from backend.app.main import app


# Win32 API memory queries without external dependencies
class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ('cb', wintypes.DWORD),
        ('PageFaultCount', wintypes.DWORD),
        ('PeakWorkingSetSize', ctypes.c_size_t),
        ('WorkingSetSize', ctypes.c_size_t),
        ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),
        ('QuotaPagedPoolUsage', ctypes.c_size_t),
        ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
        ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
        ('PagefileUsage', ctypes.c_size_t),
        ('PeakPagefileUsage', ctypes.c_size_t),
    ]

def get_process_memory_mb() -> float:
    try:
        counters = PROCESS_MEMORY_COUNTERS()
        counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
        handle = ctypes.windll.kernel32.GetCurrentProcess()
        if ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
            return counters.WorkingSetSize / (1024 * 1024)
    except Exception:
        pass
    return 0.0


async def test_ollama_provider_direct():
    print("\n--- Test 1: Direct OllamaProvider Verification ---")
    provider = OllamaProvider(
        base_url="http://127.0.0.1:11434",
        default_model="qwen2.5:3b",
        timeout_seconds=30.0,
    )
    
    # 1.1 Availability
    is_avail = await provider.is_available()
    print(f"Provider available: {is_avail}")
    assert is_avail is True, "Ollama service should be reachable"
    
    # 1.2 Model listing
    models = await provider.list_available_models()
    print(f"Available models in Ollama: {models}")
    assert any("qwen2.5:3b" in m for m in models), "qwen2.5:3b must be present"
    
    # 1.3 Streaming generation
    prompt = "Explain in one sentence what an operating system does."
    print(f"Testing stream with prompt: '{prompt}'")
    chunks: list[GenerationChunk] = []
    
    t0 = time.perf_counter()
    ttft = None
    async for chunk in provider.generate_stream(prompt=prompt, conversation_history=[]):
        if ttft is None and chunk.delta.strip():
            ttft = (time.perf_counter() - t0) * 1000
        chunks.append(chunk)
    
    total_time = (time.perf_counter() - t0) * 1000
    full_text = "".join(c.delta for c in chunks)
    last_chunk = chunks[-1] if chunks else None
    
    print(f"Response: {full_text.strip()}")
    print(f"TTFT: {ttft:.1f}ms, Total Time: {total_time:.1f}ms, Chunks: {len(chunks)}")
    if last_chunk:
        print(f"Prompt tokens: {last_chunk.prompt_tokens}, Completion tokens: {last_chunk.completion_tokens}")
    assert len(full_text.strip()) > 10, "Response should be substantive"
    assert last_chunk is not None and last_chunk.is_final is True
    print("PASS: Direct OllamaProvider generation successful!")


async def test_multi_turn_and_cancellation_via_api():
    print("\n--- Test 2: Full API Multi-turn & Cancellation via TestClient ---")
    
    # Set up dedicated SQLite DB for the test
    test_db = Path("tests/test_ollama_runtime.db")
    if test_db.exists():
        test_db.unlink()
    
    db_url = f"sqlite:///{test_db.resolve().as_posix()}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    
    # Also patch session.get_session_factory in both session module and messages module
    import backend.app.db.session as session_module
    import backend.app.api.v1.messages as messages_module
    session_module._engine = engine
    session_module._engine_target_url = db_url
    session_module._session_factory = Session
    session_module.get_session_factory = lambda eng=None: Session
    messages_module.get_session_factory = lambda eng=None: Session

    def override_get_db():
        session = Session()
        try:
            yield session
        finally:
            session.close()
            
    app.dependency_overrides[get_db] = override_get_db
    
    # Configure Ollama provider directly
    ollama_prov = OllamaProvider(base_url="http://127.0.0.1:11434", default_model="qwen2.5:3b")
    set_llm_provider(ollama_prov)
    
    with TestClient(app) as client:
        # Create conversation
        create_resp = client.post("/api/v1/conversations", json={"title": "Ollama Test"})
        assert create_resp.status_code == 201
        conv_id = create_resp.json()["id"]
        print(f"Created test conversation: {conv_id}")
        
        # Turn 1: Send message and read SSE stream
        turn1_prompt = "My favorite color is emerald green. Remember this."
        print(f"Turn 1 prompt: '{turn1_prompt}'")
        turn1_events = []
        with client.stream(
            "POST",
            f"/api/v1/conversations/{conv_id}/messages",
            json={"content": turn1_prompt, "client_message_id": "test-msg-turn-1"},
            timeout=60.0,
        ) as response:
            assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
            current_event = None
            for line in response.iter_lines():
                if line.startswith("event: "):
                    current_event = line.replace("event: ", "").strip()
                elif line.startswith("data: "):
                    payload = json.loads(line.replace("data: ", "").strip())
                    turn1_events.append((current_event, payload))
        
        event_types = [e[0] for e in turn1_events]
        assert "start" in event_types, f"Must contain 'start' event, got: {event_types}"
        assert "delta" in event_types, f"Must contain 'delta' events, got: {event_types}"
        assert "complete" in event_types, f"Must contain 'complete' event, got: {event_types}"
        
        assembled_turn1 = "".join(e[1].get("delta", "") for e in turn1_events if e[0] == "delta")
        print(f"Turn 1 response: {assembled_turn1.strip()}")
        
        # Turn 2: Follow-up referencing memory to verify conversation_history works
        turn2_prompt = "What is my favorite color?"
        print(f"Turn 2 prompt: '{turn2_prompt}'")
        turn2_events = []
        with client.stream(
            "POST",
            f"/api/v1/conversations/{conv_id}/messages",
            json={"content": turn2_prompt, "client_message_id": "test-msg-turn-2"},
            timeout=60.0,
        ) as response:
            assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
            current_event = None
            for line in response.iter_lines():
                if line.startswith("event: "):
                    current_event = line.replace("event: ", "").strip()
                elif line.startswith("data: "):
                    payload = json.loads(line.replace("data: ", "").strip())
                    turn2_events.append((current_event, payload))
        
        assembled_turn2 = "".join(e[1].get("delta", "") for e in turn2_events if e[0] == "delta")
        print(f"Turn 2 response: {assembled_turn2.strip()}")
        assert "green" in assembled_turn2.lower(), f"Expected 'green' in response, got '{assembled_turn2}'"
        print("PASS: Multi-turn context preservation verified!")
        
        # Turn 3: Cancellation test
        # Prompt a long generation and disconnect after 5 delta chunks
        cancel_prompt = "Write a 500 word detailed essay about the history of computing."
        print(f"\nTurn 3 (Cancellation): Prompt '{cancel_prompt}'")
        delta_count = 0
        cancelled_msg_id = None
        t_cancel_start = None
        t_cancel_done = None
        
        try:
            with client.stream(
                "POST",
                f"/api/v1/conversations/{conv_id}/messages",
                json={"content": cancel_prompt, "client_message_id": "test-msg-turn-3-cancel"},
                timeout=60.0,
            ) as response:
                assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
                current_event = None
                for line in response.iter_lines():
                    if line.startswith("event: "):
                        current_event = line.replace("event: ", "").strip()
                    elif line.startswith("data: "):
                        data = json.loads(line.replace("data: ", "").strip())
                        if current_event == "start":
                            cancelled_msg_id = data.get("assistant_message_id")
                        elif current_event == "delta":
                            delta_count += 1
                            if delta_count >= 5:
                                print(f"Received {delta_count} deltas, intentionally closing client response stream...")
                                t_cancel_start = time.perf_counter()
                                response.close()
                                break
        except Exception as e:
            print(f"Stream closed: {e}")
        
        t_cancel_done = time.perf_counter()
        cancel_latency_ms = (t_cancel_done - (t_cancel_start or t_cancel_done)) * 1000
        print(f"Client disconnected. Cancellation latency: {cancel_latency_ms:.2f}ms")
        
        # Wait a short moment for backend cancel handler / finally block to finalize DB record
        time.sleep(0.5)
        
        # Verify database record status
        with Session() as session:
            session.expire_all()
            db_msg = session.get(Message, cancelled_msg_id)
            assert db_msg is not None, "Message must exist in DB"
            print(f"DB Message status: {db_msg.status}, content length: {len(db_msg.content or '')}")
            assert db_msg.status == "cancelled", f"Expected cancelled status, got {db_msg.status}"
            assert len(db_msg.content or "") > 0, "Partial content should be saved"
        print("PASS: Mid-stream cancellation and partial persistence verified!")


async def run_performance_benchmarks():
    print("\n--- Test 3: Performance and Resource Benchmarking ---")
    provider = OllamaProvider(base_url="http://127.0.0.1:11434", default_model="qwen2.5:3b")
    
    prompts = [
        "Explain recursion in computer science with a simple Python code example.",
        "What is the difference between TCP and UDP? Give three bullet points.",
        "How does a database index work? Explain B-Trees in two paragraphs.",
    ]
    
    benchmark_results = []
    
    for idx, prompt in enumerate(prompts, start=1):
        mem_before_mb = get_process_memory_mb()
        
        t_start = time.perf_counter()
        ttft_ms = None
        chunks = []
        
        async for chunk in provider.generate_stream(prompt=prompt, conversation_history=[]):
            if ttft_ms is None and chunk.delta.strip():
                ttft_ms = (time.perf_counter() - t_start) * 1000
            chunks.append(chunk)
            
        t_end = time.perf_counter()
        total_time_ms = (t_end - t_start) * 1000
        mem_after_mb = get_process_memory_mb()
        
        last = chunks[-1] if chunks else None
        prompt_tokens = last.prompt_tokens if last else 0
        comp_tokens = last.completion_tokens if last else len("".join(c.delta for c in chunks).split())
        tps = (comp_tokens / (total_time_ms / 1000.0)) if total_time_ms > 0 else 0
        
        res = {
            "run": idx,
            "prompt_length_chars": len(prompt),
            "prompt_tokens": prompt_tokens,
            "completion_tokens": comp_tokens,
            "ttft_ms": round(ttft_ms or 0, 1),
            "total_time_ms": round(total_time_ms, 1),
            "tps": round(tps, 2),
            "rss_mem_mb": round(mem_after_mb, 1),
        }
        benchmark_results.append(res)
        print(f"Run {idx}: TTFT={res['ttft_ms']}ms, Total={res['total_time_ms']}ms, Tokens={comp_tokens}, TPS={res['tps']}, RAM={res['rss_mem_mb']}MB")

    # Offline/Unreachable provider failure handling
    print("\n--- Test 4: Offline Provider Graceful Degradation ---")
    bad_provider = OllamaProvider(base_url="http://127.0.0.1:19999", default_model="qwen2.5:3b", timeout_seconds=1.0)
    avail = await bad_provider.is_available()
    assert avail is False, "Bad URL must report is_available == False"
    print("Offline provider correctly reports is_available=False")
    
    threw = False
    try:
        async for _ in bad_provider.generate_stream("Hello", []):
            pass
    except (ProviderConnectionError, ProviderTimeoutError) as e:
        threw = True
        print(f"Caught expected provider error: {type(e).__name__}: {e}")
    assert threw, "Must raise ProviderConnectionError or ProviderTimeoutError when offline"
    print("PASS: Offline graceful degradation verified!")

    return benchmark_results


async def main():
    print("=== STARTING AIRA AI OLLAMA STEP 11 TEST SUITE ===")
    await test_ollama_provider_direct()
    await test_multi_turn_and_cancellation_via_api()
    benchmarks = await run_performance_benchmarks()
    
    # Save benchmark metrics to json file for inclusion in report
    out_path = os.path.join(repo_root, "tests", "ollama_benchmarks.json")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(benchmarks, f, indent=2)
    print(f"\nAll tests passed! Benchmarks saved to {out_path}")


if __name__ == "__main__":
    asyncio.run(main())
