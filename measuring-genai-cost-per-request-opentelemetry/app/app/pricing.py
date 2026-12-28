import yaml

PER_MILLION = 1_000_000


def load_prices(path):
    with open(path, encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    return data["models"], str(data["version"])


def call_cost(row, input_tokens, output_tokens, cache_read_tokens=0, cache_write_tokens=0):
    return (
        input_tokens * row["input_per_mtok"]
        + output_tokens * row["output_per_mtok"]
        + cache_read_tokens * row["cache_read_per_mtok"]
        + cache_write_tokens * row["cache_write_per_mtok"]
    ) / PER_MILLION
