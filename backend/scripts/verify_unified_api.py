"""PowerShell-friendly manual verification for the local unified API."""

import argparse
import json
from urllib.parse import urljoin

import httpx


def print_response(label: str, response: httpx.Response) -> None:
    print(f"{label}: HTTP {response.status_code}")
    try:
        print(json.dumps(response.json(), indent=2))
    except ValueError:
        print(response.text)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Call the local CodeLens health, capabilities, or analysis API."
    )
    parser.add_argument(
        "--base-url",
        default="http://localhost:8000",
        help="Local FastAPI base URL.",
    )
    parser.add_argument(
        "--repository-url",
        help="Optional public https://github.com/owner/repository URL to analyze.",
    )
    args = parser.parse_args()

    with httpx.Client(timeout=30.0) as client:
        health = client.get(urljoin(args.base_url, "/api/health"))
        print_response("Health", health)

        capabilities = client.get(urljoin(args.base_url, "/api/capabilities"))
        print_response("Capabilities", capabilities)

        if args.repository_url:
            analysis = client.post(
                urljoin(args.base_url, "/api/analyze"),
                json={"repository_url": args.repository_url},
                timeout=45.0,
            )
            print_response("Analysis", analysis)

            if analysis.status_code == 200:
                result = analysis.json()
                graph = result["dependency_graph"]["statistics"]
                print(
                    "Graph summary: "
                    f"{graph['node_count']} nodes, "
                    f"{graph['edge_count']} edges, "
                    f"{graph['circular_dependency_group_count']} circular groups"
                )
        else:
            invalid = client.post(
                urljoin(args.base_url, "/api/analyze"),
                json={"repository_url": "https://example.com/owner/repository"},
            )
            print_response("Invalid URL check", invalid)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
