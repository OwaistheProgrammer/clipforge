from clipforge.evaluation import clean_heatmap, oracle, recall_good, score_clips, window_heat

RAW = [{"start_time": i * 10.0, "end_time": (i + 1) * 10.0, "value": v}
       for i, v in enumerate([1.0, 0.2, 0.2, 0.4, 0.8, 0.4, 0.2, 0.2, 0.1, 0.1])]


def test_intro_is_ignored_and_rescaled():
    heat = clean_heatmap(RAW, ignore_first_s=10)
    assert heat[0].start == 10 and max(h.value for h in heat) == 1.0  # 0.8 becomes 1.0


def test_window_heat_is_time_weighted():
    heat = clean_heatmap(RAW, 10)
    assert window_heat(heat, 40, 50) == 1.0
    assert abs(window_heat(heat, 35, 45) - 0.75) < 1e-9


def test_scores_prefer_the_peak():
    heat = clean_heatmap(RAW, 10)
    good, bad = score_clips([(35, 55), (75, 95)], heat, 0.1, 20)
    assert good.hit and not bad.hit
    assert good.norm > bad.norm and good.norm <= 1.0
    assert oracle(heat, 20) > 0


def test_recall_good():
    assert recall_good([(0, 30)], [(10, 20), (50, 60)]) == 0.5
    assert recall_good([(0, 30)], []) is None
