"""Shared rule for which cloud provider may run, and with whose API key."""


def select_api_key(
    provider: str,
    requested: str | None,
    user_key: str | None,
    server_key: str,
) -> str | None:
    """
    Return the API key to use for `provider`, or None if it must not be called.

    - Provider named in the request: the user's key, else the server's.
    - Auto mode ("auto" or nothing): the server's key only. Nothing says which company a
      user's key belongs to, so auto mode never sends it anywhere.
    - Anything else, such as "local_ml": never called.
    """
    choice = (requested or "auto").strip().lower()
    if choice == "auto":
        return server_key or None
    if choice == provider:
        return user_key or server_key or None
    return None
