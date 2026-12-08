import { useEffect, useState } from "react";
import { api } from "../../api";
import { useLang } from "../../context/LangContext";
import VoiceRecorder from "../../components/VoiceRecorder";
import {
  Badge,
  Empty,
  Icon,
  Notice,
  PageHeading,
  Stat,
  dateTime,
} from "../../components/UI";
const EXAMPLES = [
  {
    text: "Streetlight has been off near Kakadeo market for three days.",
    category: "streetlight",
    urgency: "normal",
    department: "ELEC",
  },
  {
    text: "A live electric wire has fallen on the road and is sparking near children.",
    category: "power_fault",
    urgency: "critical",
    department: "ELEC",
  },
  {
    text: "हमारे आंगनवाड़ी भवन का निर्माण अधूरा है और बच्चे बाहर बैठते हैं।",
    category: "anganwadi",
    urgency: "normal",
    department: "WCD",
  },
];
export default function Quality() {
  const { t } = useLang();
  const [manualMinutes, setManualMinutes] = useState("");
  const [volume, setVolume] = useState(100);
  const [tab, setTab] = useState("speech"),
    [dialect, setDialect] = useState("awadhi"),
    [reference, setReference] = useState(""),
    [hypothesis, setHypothesis] = useState(""),
    [samples, setSamples] = useState([]),
    [runs, setRuns] = useState([]),
    [metrics, setMetrics] = useState(null),
    [routing, setRouting] = useState(null),
    [cases, setCases] = useState(JSON.stringify(EXAMPLES, null, 2)),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  useEffect(() => {
    api
      .qualityRuns()
      .then(setRuns)
      .catch((e) => setError(e.message));
  }, []);
  const run = async (action) => {
    setError("");
    setNotice("");
    setBusy(true);
    try {
      await action();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  const record = (blob, filename) =>
    run(async () => {
      const response = await api.transcribeAudio(
        blob,
        filename || (blob.type.includes("mp4") ? "sample.m4a" : "sample.webm"),
        dialect === "en" ? "en" : "hi",
        dialect,
      );
      setHypothesis(response.text);
    });
  const add = () => {
    if (!reference.trim()) return;
    setSamples((previous) => [...previous, { reference, hypothesis }]);
    setReference("");
    setHypothesis("");
    setMetrics(null);
  };
  const evaluate = () =>
    run(async () => {
      const result = await api.evaluateTranscripts({ dialect, samples });
      setMetrics(result);
      setRuns(await api.qualityRuns());
      setNotice(
        t(
          "Evaluation saved. Only aggregate metrics are stored.",
          "मूल्यांकन दर्ज हुआ। केवल समेकित मेट्रिक रखे जाते हैं।",
        ),
      );
    });
  const benchmark = () =>
    run(async () => {
      let parsed;
      try {
        parsed = JSON.parse(cases);
      } catch {
        throw new Error("Enter a valid JSON array of labeled examples.");
      }
      if (!Array.isArray(parsed) || !parsed.length || parsed.length > 10)
        throw new Error("Provide between 1 and 10 labeled examples.");
      setRouting(await api.benchmarkRouting(parsed));
    });
  const download = () => {
    const url = URL.createObjectURL(
      new Blob([JSON.stringify({ speech: metrics, routing }, null, 2)], {
        type: "application/json",
      }),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = "jansahayak-evaluation.json";
    link.click();
    URL.revokeObjectURL(url);
  };
  return (
    <>
      <PageHeading
        eyebrow={t("RESPONSIBLE AI", "जिम्मेदार एआई")}
        title={t("Trust is something we measure.", "भरोसा मापने से बनता है।")}
        description={t(
          "Evaluate real samples, inspect decisions, and understand the limits.",
          "वास्तविक नमूनों से गुणवत्ता जांचें और सीमाएं समझें।",
        )}
        actions={
          <button
            className="btn btn-outline"
            disabled={!metrics && !routing}
            onClick={download}
          >
            <Icon name="file" />
            {t("Export results", "परिणाम डाउनलोड करें")}
          </button>
        }
      />
      <div className="trust-grid">
        {[
          [
            "shield",
            t("Privacy by design", "निजता का ध्यान"),
            t(
              "Personal identifiers in text are masked before AI analysis.",
              "एआई विश्लेषण से पहले निजी पहचान छुपाई जाती है।",
            ),
          ],
          [
            "people",
            t("Human accountability", "अधिकारी की जवाबदेही"),
            t(
              "Uncertain routing and verification signals require review.",
              "अनिश्चित वर्गीकरण और सत्यापन की समीक्षा होती है।",
            ),
          ],
          [
            "file",
            t("Visible reasoning", "स्पष्ट कारण"),
            t(
              "Priority components, evidence signals, and actions are inspectable.",
              "प्राथमिकता, साक्ष्य और कार्रवाई का विवरण देखा जा सकता है।",
            ),
          ],
        ].map(([icon, title, text]) => (
          <section className="trust-card" key={icon}>
            <Icon name={icon} />
            <h3>{title}</h3>
            <p>{text}</p>
          </section>
        ))}
      </div>
      <div className="section-tabs">
        <button
          className={tab === "speech" ? "active" : ""}
          onClick={() => setTab("speech")}
        >
          {t("Speech evaluation", "आवाज़ का मूल्यांकन")}
        </button>
        <button
          className={tab === "routing" ? "active" : ""}
          onClick={() => setTab("routing")}
        >
          {t("Classification benchmark", "वर्गीकरण की जांच")}
        </button>
        <button
          className={tab === "history" ? "active" : ""}
          onClick={() => setTab("history")}
        >
          {t("Evaluation history", "मूल्यांकन इतिहास")}
        </button>
      </div>
      <Notice tone="error">{error}</Notice>
      <Notice tone="success">{notice}</Notice>
      {tab === "speech" && (
        <div className="analytics-grid">
          <section className="panel">
            <div className="panel-heading">
              <div>
                <h2>{t("Evaluate transcription", "लिखे गए संदेश की जांच")}</h2>
                <p>
                  {t(
                    "Use consented recordings and a human-written reference.",
                    "अनुमति वाले रिकॉर्डिंग और व्यक्ति द्वारा लिखे संदर्भ का उपयोग करें।",
                  )}
                </p>
              </div>
              <Badge tone="amber">
                {t(
                  "Regional speech validation pending",
                  "क्षेत्रीय आवाज़ का सत्यापन बाकी",
                )}
              </Badge>
            </div>
            <label className="field-label">
              {t("Language / dialect", "भाषा / बोली")}
              <select
                value={dialect}
                disabled={busy || samples.length > 0}
                onChange={(e) => setDialect(e.target.value)}
              >
                <option value="awadhi">Awadhi · अवधी</option>
                <option value="bhojpuri">Bhojpuri · भोजपुरी</option>
                <option value="hi">Hindi · हिन्दी</option>
                <option value="en">English</option>
                <option value="hinglish">Hinglish</option>
              </select>
            </label>
            <VoiceRecorder disabled={busy} onRecorded={record} />
            <label className="field-label">
              {t("Human reference transcript", "व्यक्ति द्वारा लिखा सही संदेश")}
              <textarea
                rows={3}
                maxLength={2000}
                value={reference}
                onChange={(e) => setReference(e.target.value)}
              />
            </label>
            <label className="field-label">
              {t("Provider transcript", "सेवा द्वारा लिखा संदेश")}
              <textarea
                rows={3}
                maxLength={2000}
                value={hypothesis}
                onChange={(e) => setHypothesis(e.target.value)}
              />
            </label>
            <button
              className="btn btn-outline"
              disabled={busy || !reference.trim() || samples.length >= 50}
              onClick={add}
            >
              {t("Add sample", "नमूना जोड़ें")}
            </button>
          </section>
          <section className="panel">
            <div className="panel-heading">
              <h2>{t("Your evaluation set", "मूल्यांकन के नमूने")}</h2>
              <Badge>{samples.length}/50</Badge>
            </div>
            {samples.length ? (
              <>
                {samples.map((sample, index) => (
                  <div className="sample-row" key={index}>
                    <div>
                      <strong>
                        {t("Reference", "संदर्भ")}: {sample.reference}
                      </strong>
                      <p>
                        {t("Transcript", "लिखा संदेश")}:{" "}
                        {sample.hypothesis || "(empty)"}
                      </p>
                    </div>
                    <button
                      className="icon-btn"
                      aria-label={`Remove sample ${index + 1}`}
                      onClick={() => {
                        setSamples(samples.filter((_, i) => i !== index));
                        setMetrics(null);
                      }}
                      disabled={busy}
                    >
                      <Icon name="close" size={17} />
                    </button>
                  </div>
                ))}
                <button
                  className="btn btn-primary"
                  disabled={busy}
                  onClick={evaluate}
                >
                  {busy
                    ? t("Evaluating…", "जांच जारी…")
                    : t("Measure word error rate", "शब्द त्रुटि दर मापें")}
                </button>
              </>
            ) : (
              <Empty
                title={t(
                  "Start with a real recording",
                  "वास्तविक रिकॉर्डिंग से शुरू करें",
                )}
                description={t(
                  "Add samples to measure word error rate. We don’t prefill an accuracy claim.",
                  "शब्द त्रुटि दर मापने के लिए नमूने जोड़ें।",
                )}
              />
            )}{" "}
            {metrics && (
              <>
                <div className="quality-result">
                  <strong>{(metrics.wer * 100).toFixed(1)}%</strong>
                  <span>
                    {t(
                      "Word error rate · lower is better",
                      "शब्द त्रुटि दर · कम होना बेहतर",
                    )}
                  </span>
                </div>
                <p>
                  {metrics.word_errors} errors / {metrics.reference_words}{" "}
                  reference words · {metrics.sample_count} samples
                </p>
                <Notice tone="warning">{metrics.note}</Notice>
              </>
            )}
          </section>
        </div>
      )}
      {tab === "routing" && (
        <div className="analytics-grid">
          <section className="panel">
            <div className="panel-heading">
              <div>
                <h2>
                  {t("Run a labeled classification test", "लेबल वाले नमूनों से जांच")}
                </h2>
                <p>
                  {t(
                    "Calls the configured AI provider. Up to 10 examples per run.",
                    "तय एआई सेवा का उपयोग होता है। हर जांच में अधिकतम 10 नमूने।",
                  )}
                </p>
              </div>
            </div>
            <Notice>
              {t(
                "The starter examples are synthetic. Replace them with independently labeled cases for credible evaluation.",
                "शुरुआती नमूने कृत्रिम हैं। भरोसेमंद मूल्यांकन के लिए स्वतंत्र लेबल वाले मामले दें।",
              )}
            </Notice>
            <label className="field-label" htmlFor="benchmark-input">
              {t("Labeled examples · JSON", "लेबल वाले नमूने · JSON")}
            </label>
            <textarea
              id="benchmark-input"
              className="code-input"
              rows={15}
              value={cases}
              onChange={(e) => setCases(e.target.value)}
            />
            <button
              className="btn btn-primary"
              disabled={busy}
              onClick={benchmark}
            >
              {busy
                ? t("Running benchmark…", "जांच जारी…")
                : t("Run benchmark", "जांच चलाएं")}
            </button>
          </section>
          <section className="panel">
            <h2>{t("Measured results", "मापे गए परिणाम")}</h2>
            {routing ? (
              <>
                <div className="stats-grid two">
                  <Stat
                    label="Category inclusion"
                    value={`${(routing.category_accuracy * 100).toFixed(1)}%`}
                    note={`${routing.sample_count} supplied samples`}
                  />
                  <Stat
                    label="Critical-case recall"
                    value={
                      routing.critical_recall === null
                        ? "N/A"
                        : `${(routing.critical_recall * 100).toFixed(1)}%`
                    }
                    note="On labeled critical samples"
                  />
                  <Stat
                    label="Configured desk routing"
                    value={
                      routing.routing_accuracy === null
                        ? "N/A"
                        : `${(routing.routing_accuracy * 100).toFixed(1)}%`
                    }
                    note="Only examples with expected departments"
                  />
                </div>
                <p>
                  Mean analysis latency:{" "}
                  <strong>{routing.mean_latency_ms.toLocaleString()} ms</strong>
                </p>
                {routing.samples.map((sample, i) => (
                  <div className="sample-row" key={i}>
                    <div>
                      <strong>{sample.expected_category}</strong>
                      <p>{sample.predicted_categories.join(", ")}</p>
                    </div>
                    <Badge tone={sample.correct ? "green" : "red"}>
                      {sample.correct ? "Matched" : "Mismatch"}
                    </Badge>
                  </div>
                ))}
                <Notice>{routing.note}</Notice>
                <div className="detail-section">
                  <h3>
                    {t(
                      "Estimate the triage-time opportunity",
                      "वर्गीकरण में संभावित समय की बचत",
                    )}
                  </h3>
                  <label className="field-label">
                    {t(
                      "Your observed manual triage time · minutes per case",
                      "आपके अवलोकन के अनुसार मैनुअल वर्गीकरण · मिनट प्रति मामला",
                    )}
                    <input
                      type="number"
                      min="0.1"
                      step="0.1"
                      value={manualMinutes}
                      onChange={(e) => setManualMinutes(e.target.value)}
                      placeholder="Enter your measured baseline"
                    />
                  </label>
                  <label className="field-label">
                    {t("Number of cases", "मामलों की संख्या")}
                    <input
                      type="number"
                      min="1"
                      max="1000000"
                      value={volume}
                      onChange={(e) => setVolume(Number(e.target.value))}
                    />
                  </label>
                  {Number(manualMinutes) > 0 && volume > 0 && (
                    <Notice>
                      {Math.max(
                        0,
                        ((Number(manualMinutes) * 60 -
                          routing.mean_latency_ms / 1000) *
                          volume) /
                          3600,
                      ).toFixed(1)}{" "}
                      {t(
                        "potential staff-hours saved on initial analysis.",
                        "शुरुआती विश्लेषण में संभावित घंटों की बचत।",
                      )}
                    </Notice>
                  )}
                  <p className="caption">
                    {t(
                      "Scenario estimate using your manual baseline and this run’s AI latency. Excludes transcription, review, routing corrections and resolution; not a measured operational saving.",
                      "यह आपके आधार समय और एआई समय का अनुमान है। इसमें आवाज़, समीक्षा, सुधार और समाधान शामिल नहीं हैं।",
                    )}
                  </p>
                </div>
              </>
            ) : (
              <Empty
                title={t("Evidence, not assumptions", "साक्ष्य पर आधारित परिणाम")}
                description={t(
                  "Run the benchmark to see measured category accuracy, critical-case recall and latency.",
                  "वर्गीकरण, गंभीर मामलों और समय की जांच के लिए बेंचमार्क चलाएं।",
                )}
              />
            )}
          </section>
        </div>
      )}
      {tab === "history" && (
        <section className="panel table-panel">
          <div className="panel-heading">
            <h2>{t("Saved speech evaluations", "सहेजे गए आवाज़ मूल्यांकन")}</h2>
          </div>
          {runs.length ? (
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Language</th>
                    <th>Samples</th>
                    <th>Word error rate</th>
                    <th>Time · IST</th>
                  </tr>
                </thead>
                <tbody>
                  {runs.map((item) => (
                    <tr key={item.id}>
                      <td>{item.dialect}</td>
                      <td>{item.sample_count}</td>
                      <td>{(item.metrics.wer * 100).toFixed(1)}%</td>
                      <td>{dateTime(item.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <Empty
              title={t(
                "No evaluation results saved yet",
                "अभी कोई मूल्यांकन दर्ज नहीं",
              )}
            />
          )}
          <p className="panel-caption">
            {t(
              "Saved results contain aggregate error counts, not recordings or transcript text.",
              "सहेजे परिणाम में त्रुटि संख्या है, रिकॉर्डिंग या संदेश नहीं।",
            )}
          </p>
        </section>
      )}
    </>
  );
}
