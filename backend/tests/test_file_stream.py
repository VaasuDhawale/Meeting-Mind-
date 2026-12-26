import asyncio
import io
import httpx
from app.services.file_stream import stream_file_chunks

def test_chunks_are_bounded_and_complete():
    async def collect():
        return [chunk async for chunk in stream_file_chunks(io.BytesIO(b"abcdefg"), 3)]
    assert asyncio.run(collect()) == [b"abc", b"def", b"g"]

def test_httpx_stream_with_content_length():
    async def run():
        async def handler(request):
            assert request.headers["Content-Length"] == "7"
            assert await request.aread() == b"abcdefg"
            return httpx.Response(200)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            response = await client.post(
                "https://example.test/upload", headers={"Content-Length": "7"},
                content=stream_file_chunks(io.BytesIO(b"abcdefg"), 3))
        assert response.status_code == 200
    asyncio.run(run())