import type { FormEvent } from "react";
import { diagramTypes, edgeNames, newEdge, nodeNames } from "./diagrams";
import type { Attribute, Cardinality, Diagram, DiagramEdge, DiagramNode, EdgeKind, NodeKind } from "./diagrams";

const cardinalities: Cardinality[] = ["0..1", "1", "0..*", "1..*"];
const attributeKeys: Attribute["key"][] = ["", "PK", "FK", "UK", "PK, FK"];

export function DiagramStructure({ graph, busy, onChange, onCompile }: {
  graph: Diagram;
  busy: boolean;
  onChange: (graph: Diagram) => void;
  onCompile: () => void;
}) {
  const config = diagramTypes[graph.kind];
  const entity = graph.kind === "er";
  const sequence = graph.kind === "sequence";
  const usecase = graph.kind === "usecase";
  function updateNode(index: number, value: Partial<DiagramNode>) {
    onChange({ ...graph, nodes: graph.nodes.map((node, position) => position === index ? { ...node, ...value } : node) });
  }

  function updateEdge(index: number, value: Partial<DiagramEdge>) {
    onChange({ ...graph, edges: graph.edges.map((edge, position) => position === index ? { ...edge, ...value } : edge) });
  }

  function moveEdge(index: number, direction: number) {
    const edges = [...graph.edges];
    const destination = index + direction;
    [edges[index], edges[destination]] = [edges[destination], edges[index]];
    onChange({ ...graph, edges });
  }

  function removeNode(id: string) {
    onChange({
      ...graph,
      nodes: graph.nodes.filter((node) => node.id !== id),
      edges: graph.edges.filter((edge) => edge.source !== id && edge.target !== id),
    });
  }

  function addNode() {
    const id = "node_" + crypto.randomUUID().replaceAll("-", "").slice(0, 24);
    onChange({ ...graph, nodes: [...graph.nodes, { id, kind: config.nodes[0], label: "", attributes: [] }] });
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    onCompile();
  }

  return <form onSubmit={submit} className="diagram-structure">
    <fieldset disabled={busy} className="diagram-fields">
      <label className="input-group">{usecase ? "系统边界名称" : "图稿标题"}
        <input required maxLength={100} value={graph.title} onChange={(event) => onChange({ ...graph, title: event.target.value })} />
      </label>
      {graph.kind === "dfd" && <label className="input-group">数据流层级
        <select value={graph.level} onChange={(event) => onChange({ ...graph, level: event.target.value as Diagram["level"] })}>
          <option value="context">系统上下文图</option>
          <option value="level1">一级分解图</option>
        </select>
      </label>}
      <div className="diagram-field-heading">
        <h3>{entity ? "实体" : sequence ? "参与模块" : "节点"}</h3>
        <button className="text-button" type="button" onClick={addNode} disabled={graph.nodes.length >= 50}>添加{entity ? "实体" : "节点"}</button>
      </div>
      {graph.nodes.map((node, index) => <div className="diagram-row" key={node.id}>
        <div className="diagram-row-heading">
          <strong>{entity ? "实体" : "节点"} {index + 1}</strong>
          <button className="text-button" type="button" onClick={() => removeNode(node.id)}
            aria-label={`移除节点 ${node.label || index + 1}`}>移除</button>
        </div>
        <div className={entity ? "" : "diagram-pair"}>
          <label className="input-group">名称
            <input required maxLength={100} value={node.label} onChange={(event) => updateNode(index, { label: event.target.value })} />
          </label>
          {!entity && <label className="input-group">节点类型
            <select value={node.kind} onChange={(event) => updateNode(index, { kind: event.target.value as NodeKind })}>
              {config.nodes.map((kind) => <option key={kind} value={kind}>{nodeNames[kind]}</option>)}
              {!config.nodes.includes(node.kind) && <option value={node.kind}>{nodeNames[node.kind]}</option>}
            </select>
          </label>}
        </div>
        {entity && <AttributeFields attributes={node.attributes} onChange={(attributes) => updateNode(index, { attributes })} />}
      </div>)}
      <div className="diagram-field-heading">
        <h3>{sequence ? "消息顺序" : graph.kind === "dfd" ? "数据流" : "关系"}</h3>
        <button className="text-button" type="button" disabled={!graph.nodes.length || graph.edges.length >= 100}
          onClick={() => onChange({ ...graph, edges: [...graph.edges, newEdge(graph.nodes[0].id, graph.nodes[1]?.id ?? graph.nodes[0].id)] })}>
          添加{sequence ? "消息" : graph.kind === "dfd" ? "数据流" : "关系"}
        </button>
      </div>
      {graph.edges.map((edge, index) => <div className="diagram-row" key={index}>
        <div className="diagram-row-heading">
          <strong>{sequence ? "消息" : "关系"} {index + 1}</strong>
          <div>
            {sequence && <>
              <button className="text-button" type="button" disabled={index === 0} onClick={() => moveEdge(index, -1)} aria-label={`上移消息 ${index + 1}`}>↑</button>
              <button className="text-button" type="button" disabled={index === graph.edges.length - 1} onClick={() => moveEdge(index, 1)} aria-label={`下移消息 ${index + 1}`}>↓</button>
            </>}
            <button className="text-button" type="button" onClick={() => onChange({ ...graph, edges: graph.edges.filter((_, position) => position !== index) })}
              aria-label={`移除关系 ${index + 1}`}>移除</button>
          </div>
        </div>
        <div className="diagram-pair">
          {(["source", "target"] as const).map((end) => <label className="input-group" key={end}>{end === "source" ? "起点" : "终点"}
            <select required value={edge[end]} onChange={(event) => updateEdge(index, { [end]: event.target.value })}>
              {!graph.nodes.some((node) => node.id === edge[end]) && <option value={edge[end]}>待选择节点</option>}
              {graph.nodes.map((node) => <option key={node.id} value={node.id}>{node.label || node.id}</option>)}
            </select>
          </label>)}
        </div>
        {config.edges.length > 1 && <label className="input-group">{sequence ? "消息类型" : "关系类型"}
          <select value={edge.kind} onChange={(event) => updateEdge(index, { kind: event.target.value as EdgeKind })}>
            {config.edges.map((kind) => <option key={kind} value={kind}>{kind === "link" && sequence ? "调用" : edgeNames[kind]}</option>)}
            {!config.edges.includes(edge.kind) && <option value={edge.kind}>{edgeNames[edge.kind]}</option>}
          </select>
        </label>}
        {!usecase && <label className="input-group">{sequence ? "消息内容" : graph.kind === "dfd" ? "数据名称" : "关系名称"}
          <input required={sequence || graph.kind === "dfd"} maxLength={110} value={edge.label}
            onChange={(event) => updateEdge(index, { label: event.target.value })} />
        </label>}
        {entity && <div className="diagram-pair">
          {(["source_cardinality", "target_cardinality"] as const).map((key) => <label className="input-group" key={key}>
            {key === "source_cardinality" ? "起点基数" : "终点基数"}
            <select value={edge[key] ?? ""} onChange={(event) => updateEdge(index, { [key]: event.target.value || null })}>
              <option value="">待确认</option>
              {cardinalities.map((value) => <option key={value} value={value}>{value}</option>)}
            </select>
          </label>)}
        </div>}
        {sequence && <label className="input-group">执行条件（可选）
          <input maxLength={110} value={edge.condition} onChange={(event) => updateEdge(index, { condition: event.target.value })} />
        </label>}
      </div>)}
      <div className="actions"><button className="primary" type="submit">按结构生成图形</button></div>
    </fieldset>
  </form>;
}

function AttributeFields({ attributes, onChange }: { attributes: Attribute[]; onChange: (attributes: Attribute[]) => void }) {
  function edit(index: number, value: Partial<Attribute>) {
    onChange(attributes.map((attribute, position) => index === position ? { ...attribute, ...value } : attribute));
  }
  return <div className="diagram-attributes">
    {attributes.map((attribute, index) => <div className="diagram-attribute" key={index}>
      <label className="input-group">字段名
        <input required pattern="[A-Za-z_][A-Za-z0-9_]*" maxLength={40} value={attribute.name}
          onChange={(event) => edit(index, { name: event.target.value })} />
      </label>
      <label className="input-group">数据类型
        <input required maxLength={32} value={attribute.type} onChange={(event) => edit(index, { type: event.target.value })} />
      </label>
      <label className="input-group">键
        <select value={attribute.key} onChange={(event) => edit(index, { key: event.target.value as Attribute["key"] })}>
          {attributeKeys.map((key) => <option key={key} value={key}>{key || "普通"}</option>)}
        </select>
      </label>
      <button className="text-button" type="button" aria-label={`移除字段 ${index + 1}`}
        onClick={() => onChange(attributes.filter((_, position) => position !== index))}>×</button>
    </div>)}
    <button className="text-button" type="button" disabled={attributes.length >= 24}
      onClick={() => onChange([...attributes, { name: "", type: "string", key: "" }])}>添加字段</button>
  </div>;
}
