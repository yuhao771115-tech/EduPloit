import json

from openai import APIStatusError, OpenAI, OpenAIError

from app.settings import get_settings


def main() -> int:
    settings = get_settings()
    if not settings.dashscope_api_key or not settings.dashscope_api_key.get_secret_value():
        print("DASHSCOPE_API_KEY is not configured.")
        return 1

    try:
        with OpenAI(
            api_key=settings.dashscope_api_key.get_secret_value(),
            base_url=settings.dashscope_base_url,
            max_retries=0,
            timeout=15,
        ) as client:
            reply = client.chat.completions.create(
                model=settings.dashscope_chat_model,
                messages=[
                    {"role": "system", "content": "Reply only with a JSON object."},
                    {"role": "user", "content": 'Return this JSON: {"status":"ok"}'},
                ],
                response_format={"type": "json_object"},
                extra_body={"enable_thinking": False},
                max_tokens=32,
            )
            content = reply.choices[0].message.content if reply.choices else None
            if json.loads(content or "null") != {"status": "ok"}:
                print("Qwen did not return the expected JSON object.")
                return 1
            print("Qwen structured chat succeeded.")

            embedding = client.embeddings.create(
                model=settings.dashscope_embedding_model,
                input="EduPloit development environment check",
                dimensions=settings.dashscope_embedding_dimensions,
                encoding_format="float",
            )
            dimensions = len(embedding.data[0].embedding) if embedding.data else 0
            if dimensions != settings.dashscope_embedding_dimensions:
                print(f"Unexpected embedding dimensions: {dimensions}")
                return 1
            print(f"Embedding succeeded with {dimensions} dimensions.")
    except APIStatusError as error:
        print(f"DashScope returned HTTP {error.status_code}.")
        return 1
    except (OpenAIError, json.JSONDecodeError) as error:
        print(f"Model API check failed: {type(error).__name__}.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
