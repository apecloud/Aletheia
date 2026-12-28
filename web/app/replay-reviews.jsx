function downloadReplayJson(payload, filename) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function ReplayReviewComparison({ tenant, report, verdicts, followUps, t, compareReviews = compareReplayReviews,
  filenameSuffix = "comparison" }) {
  const [comparison, setComparison] = React.useState(null);
  const [loading, setLoading] = React.useState(false);
  const sequence = React.useRef(0);
  React.useEffect(() => () => { sequence.current += 1; }, []);
  const messages = {
    invalid_file: t("Could not read a review export.", "无法读取审核意见导出文件。"),
    other_comparison: t("Different tenant, action or conditions.", "租户、动作或条件不同。"),
    other_revision: t("Case or revision unavailable in this replay.", "当前回放中没有该案例或版本。"),
    different_case: t("Exported case differs from the replay.", "文件中的案例内容与当前回放不同。"),
    invalid_review: t("Incomplete or inconsistent review.", "审核意见不完整或与判定不一致。"),
  };
  async function selectFiles(event) {
    const files = Array.from(event.target.files);
    const selected = ++sequence.current;
    setComparison(null);
    setLoading(files.length > 0);
    event.target.value = "";
    if (!files.length) return;
    try {
      const documents = await Promise.all(files.map(async (file, index) => {
        const source = (index + 1) + ". " + file.name;
        try { return { source, data: JSON.parse(await file.text()) }; }
        catch { return { source, data: null }; }
      }));
      if (selected === sequence.current) setComparison(compareReviews(documents, tenant, report, followUps));
    } finally {
      if (selected === sequence.current) setLoading(false);
    }
  }
  return <details style={{ marginBlock: 12 }}>
    <summary>{t("Compare review exports", "对照多份审核意见")}</summary>
    <label>{t("Select review JSON files from this comparison", "选择本次回放的审核 JSON 文件")}
      <input type="file" accept=".json,application/json" multiple onChange={selectFiles} />
    </label>
    {loading && <p role="status">{t("Reading files…", "正在读取文件…")}</p>}
    {comparison && <>
      <p role="status">{t("Matched cases", "匹配案例")} {comparison.cases.length}
        {" · "}{t("Verdict disagreements", "判定分歧")} {comparison.cases.filter(row => row.verdict_disagreement).length}
        {" · "}{t("Next-step disagreements", "处理分歧")} {comparison.cases.filter(row => row.follow_up_disagreement).length}</p>
      {comparison.issues.length > 0 && <ul>{comparison.issues.map((issue, index) =>
        <li key={index}>{issue.source} {issue.case_id} · {messages[issue.code]}</li>)}</ul>}
      {comparison.cases.map(row => <details key={row.id}>
        <summary>{row.subject_type} #{row.number} · {row.snapshot === "captured" ? t("Captured sample", "采集样本") : t("Field omitted", "字段缺失样本")}
          {row.verdict_disagreement && " · " + t("Verdict disagreement", "判定分歧")}
          {row.follow_up_disagreement && " · " + t("Next-step disagreement", "处理分歧")}</summary>
        <p>{row.question}</p>
        <p>{t("Candidate verdict", "候选判定")} · {verdicts[row.after?.trigger_status || "unknown"]}</p>
        <ul>{row.reviews.map((review, index) => <li key={index}><strong>{verdicts[review.reviewed_verdict]} · {followUps[review.follow_up]}</strong>
          <p>{review.reason}</p><small>{review.sources.join(" / ")}</small></li>)}</ul>
      </details>)}
      {comparison.cases.length > 0 && <button type="button" className="btn sm" onClick={() => downloadReplayJson(comparison, (report.action || report.relation) + "-" + filenameSuffix + ".json")}>
        {t("Export comparison (JSON)", "导出对照结果（JSON）")}</button>}
    </>}
  </details>;
}
