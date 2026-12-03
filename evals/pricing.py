"""모델별 토큰 단가와 속도/비용 계산 (평가 스크립트 공통).

단가 단위는 USD per MTok(100만 토큰)이며 기준일은 2026-11-21 이다.
단가표에 없는 모델로 비용을 계산하려 하면 UnknownModelError 로 명확히 실패한다(조용히 0원으로 처리하지 않음).
"""

PRICING_DATE = "2026-11-21"

# 출처와 가정 (기준일 2026-11-21)
# - input 0.10, output 0.50: claude-haiku-5-5 공시 단가 (claude-api 문서 models.md, 프롬프트 100K 토큰 이하 구간).
# - cache_read 0.01 (= input x 0.1), cache_write 0.125 (= input x 1.25, 5분 TTL):
#   이 모델의 캐시 단가는 문서에 명시되어 있지 않아, 입력 단가의 배율로 "가정"한 값이다.
#   실제 청구액과 다를 수 있으므로 캐시를 많이 쓰는 실험은 비용을 참고용으로만 본다.
# - usage.input_tokens 에는 캐시 토큰이 포함되지 않는다(cache_read/cache_creation 이 별도 필드).
# - usage.output_tokens 에는 thinking 토큰이 포함된다.
PRICES = {
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50, "cache_read": 0.01, "cache_write": 0.125},
}


class UnknownModelError(ValueError):
    """단가표에 없는 모델일 때 발생한다."""


def _price(model):
    try:
        return PRICES[model]
    except KeyError:
        known = ", ".join(sorted(PRICES))
        raise UnknownModelError(
            f"단가가 등록되지 않은 모델입니다: {model!r} (등록된 모델: {known}). "
            "evals/pricing.py 의 PRICES 에 단가를 추가해 주세요."
        ) from None


def pricing_label(model):
    """CSV 의 pricing 컬럼 값. 예: "claude-haiku-5-5@2026-11-21"."""
    _price(model)
    return f"{model}@{PRICING_DATE}"


def cost_usd(input_tokens, output_tokens, cache_read, cache_write, model):
    """토큰 수로 비용(USD)을 계산한다. 각 토큰 수는 None 이면 0으로 본다."""
    p = _price(model)
    return (
        (input_tokens or 0) * p["input"]
        + (output_tokens or 0) * p["output"]
        + (cache_read or 0) * p["cache_read"]
        + (cache_write or 0) * p["cache_write"]
    ) / 1_000_000


def percentile(values, q):
    """선형 보간 percentile (numpy 기본값과 같은 방식). q 는 0~100. 빈 리스트면 None.

    정렬한 값 v[0..n-1] 에서 위치 k = (n-1) * q/100 을 잡고, v[floor(k)] 와 v[ceil(k)] 를 비례해 섞는다.
    """
    if not values:
        return None
    v = sorted(values)
    k = (len(v) - 1) * q / 100
    lo = int(k)
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def latency_stats(values):
    """지연 시간 리스트 -> {"avg", "p50", "p95"}. 빈 리스트면 None."""
    if not values:
        return None
    return {
        "avg": sum(values) / len(values),
        "p50": percentile(values, 50),
        "p95": percentile(values, 95),
    }
