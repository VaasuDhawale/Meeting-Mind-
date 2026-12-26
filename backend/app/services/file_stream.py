async def stream_file_chunks(file, chunk_size=1024 * 1024):
    """Yield bounded chunks from an open binary file for an async request."""
    while True:
        chunk = file.read(chunk_size)
        if not chunk:
            break
        yield chunk
