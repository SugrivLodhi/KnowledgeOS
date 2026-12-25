import { describe, expect, it } from "vitest";
import { describeConfig, parseCases } from "./evaluations";

describe("parseCases", () => {
  it("accepts a JSON array", () => {
    expect(parseCases('[{"question":"Q1","expected_sources":["a.md"]}]')).toEqual([
      { question: "Q1", expected_answer: null, expected_sources: ["a.md"], expected_tools: [] },
    ]);
  });
  it("accepts a dataset file object with cases", () => {
    const out = parseCases(
      JSON.stringify({
        name: "x",
        cases: [{ question: "Q", expected_answer: "A", expected_tools: ["knowledge_search"] }],
      }),
    );
    expect(out[0]).toMatchObject({ expected_answer: "A", expected_tools: ["knowledge_search"] });
  });
  it("accepts JSONL", () => {
    expect(parseCases('{"question":"A"}\n\n{"question":"B"}\n')).toHaveLength(2);
  });
  it("returns nothing for blank input", () => {
    expect(parseCases("   ")).toEqual([]);
  });
  it.each([
    ['[{"expected_sources":[]}]', /missing a question/],
    ['[{"question":"Q","expected_sources":"a.md"}]', /list of strings/],
    ['{"question":"A"}\nnot json', /Line 2/],
    ['{"foo":1}', /Expected a JSON array/],
  ])("rejects %s", (input, msg) => {
    expect(() => parseCases(input)).toThrow(msg);
  });
});

describe("describeConfig", () => {
  it("summarises a run config", () => {
    expect(describeConfig({ mode: "keyword", top_k: 3, rerank: true, generate_answers: false })).toBe(
      "keyword retrieval · top 3 · rerank · retrieval only",
    );
    expect(describeConfig({ judge: true, assistant_id: "x" })).toBe(
      "hybrid retrieval · top 5 · LLM judge · via assistant",
    );
  });
});
