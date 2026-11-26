export const diagramApi = "/diagrams";
export type DiagramKind = "dfd" | "usecase" | "er" | "architecture" | "sequence" | "flowchart";
export type NodeKind = "external" | "process" | "store" | "actor" | "usecase" | "entity" | "client" | "service"
  | "database" | "participant" | "start" | "decision" | "end";
export type EdgeKind = "link" | "include" | "extend" | "generalization" | "identifying" | "reply";
export type Cardinality = "0..1" | "1" | "0..*" | "1..*";
export type Attribute = { name: string; type: string; key: "" | "PK" | "FK" | "UK" | "PK, FK" };
export type DiagramNode = { id: string; kind: NodeKind; label: string; attributes: Attribute[] };
export type DiagramEdge = {
  source: string;
  target: string;
  kind: EdgeKind;
  label: string;
  source_cardinality: Cardinality | null;
  target_cardinality: Cardinality | null;
  condition: string;
};
export type Diagram = { kind: DiagramKind; title: string; level: "context" | "level1"; nodes: DiagramNode[]; edges: DiagramEdge[] };
export type DiagramDraft = { graph: Diagram; reason: string; questions: string[] };
export type DiagramSummary = { id: string; kind: DiagramKind; title: string; updated_at: string };
export type DiagramDocument = { id: string; graph: Diagram; description: string; code: string; revision: number; updated_at: string };

export const nodeNames: Record<NodeKind, string> = {
  external: "外部实体", process: "处理过程", store: "数据存储", actor: "参与者", usecase: "用例", entity: "实体",
  client: "客户端", service: "服务模块", database: "数据库", participant: "参与模块", start: "开始", decision: "判断", end: "结束",
};
export const edgeNames: Record<EdgeKind, string> = {
  link: "关联", include: "包含", extend: "扩展", generalization: "泛化", identifying: "标识关系", reply: "返回",
};
export type DiagramConfig = { name: string; use: string; guide: string; nodes: NodeKind[]; edges: EdgeKind[] };
export const diagramTypes: Record<DiagramKind, DiagramConfig> = {
  dfd: { name: "数据流图", use: "数据来源与去向", guide: "写清外部实体、处理过程、存储和每股数据的流向。", nodes: ["external", "process", "store"], edges: ["link"] },
  usecase: { name: "用例图", use: "角色与系统功能", guide: "写清系统边界、参与者和他们能执行的用例。", nodes: ["actor", "usecase"], edges: ["link", "include", "extend", "generalization"] },
  er: { name: "E-R 图", use: "实体与数据关系", guide: "列出实体、字段、主外键和每段关系的两端基数。", nodes: ["entity"], edges: ["link", "identifying"] },
  architecture: { name: "系统架构图", use: "模块与依赖", guide: "描述客户端、服务、数据库和外部系统如何协作。", nodes: ["client", "service", "database", "external"], edges: ["link"] },
  sequence: { name: "时序图", use: "调用与响应顺序", guide: "按先后列出参与模块、调用、响应和可能的异常情况。", nodes: ["actor", "participant"], edges: ["link", "reply"] },
  flowchart: { name: "流程图", use: "步骤与判断分支", guide: "列出开始、处理、判断和结束，说明每个判断条件对应哪个分支。", nodes: ["start", "process", "decision", "end"], edges: ["link"] },
};

export function newEdge(source: string, target: string, label = "", options: Partial<DiagramEdge> = {}): DiagramEdge {
  return { source, target, label, kind: "link", source_cardinality: null, target_cardinality: null, condition: "", ...options };
}

function node(id: string, kind: NodeKind, label: string, attributes: Attribute[] = []): DiagramNode {
  return { id, kind, label, attributes };
}

export function exampleDiagram(kind: DiagramKind): Diagram {
  const borrower = "读者";
  const examples: Record<DiagramKind, Pick<Diagram, "title" | "nodes" | "edges">> = {
    dfd: {
      title: "图书借阅数据流",
      nodes: [node("reader", "external", borrower), node("loan", "process", "1.0 处理借阅"), node("records", "store", "D1 借阅记录")],
      edges: [newEdge("reader", "loan", "借阅申请"), newEdge("loan", "records", "借阅记录"),
        newEdge("records", "loan", "在借信息"), newEdge("loan", "reader", "借阅结果")],
    },
    usecase: {
      title: "图书借阅系统",
      nodes: [node("reader", "actor", borrower), node("loan", "usecase", "借阅图书"), node("check", "usecase", "检查库存"),
        node("renew", "usecase", "续借图书")],
      edges: [newEdge("reader", "loan"), newEdge("reader", "renew"), newEdge("loan", "check", "", { kind: "include" })],
    },
    er: {
      title: "图书借阅数据模型",
      nodes: [node("reader", "entity", borrower, [{ name: "reader_id", type: "int", key: "PK" }]),
        node("loan", "entity", "借阅记录", [{ name: "loan_id", type: "int", key: "PK" }, { name: "reader_id", type: "int", key: "FK" },
          { name: "due_on", type: "date", key: "" }]),
        node("book", "entity", "图书", [{ name: "book_id", type: "int", key: "PK" }])],
      edges: [newEdge("reader", "loan", "发起", { source_cardinality: "1", target_cardinality: "0..*" }),
        newEdge("book", "loan", "关联", { source_cardinality: "1", target_cardinality: "0..*" })],
    },
    architecture: {
      title: "图书借阅系统架构",
      nodes: [node("web", "client", "读者网页"), node("api", "service", "借阅服务"),
        node("db", "database", "借阅数据库"), node("mail", "external", "通知服务")],
      edges: [newEdge("web", "api", "HTTPS 请求"), newEdge("api", "db", "查询与写入"), newEdge("api", "mail", "借阅通知")],
    },
    sequence: {
      title: "提交图书借阅申请",
      nodes: [node("reader", "actor", borrower), node("api", "participant", "借阅服务"), node("db", "participant", "图书数据库")],
      edges: [newEdge("reader", "api", "提交借阅申请"), newEdge("api", "db", "查询库存"),
        newEdge("db", "api", "返回库存", { kind: "reply" }),
        newEdge("api", "reader", "提示图书不可借", { kind: "reply", condition: "库存为零" })],
    },
    flowchart: {
      title: "图书借阅办理流程",
      nodes: [node("begin", "start", "开始"), node("check", "decision", "有可借库存？"),
        node("record", "process", "生成借阅记录"), node("notice", "process", "提示预约"), node("finish", "end", "结束")],
      edges: [newEdge("begin", "check"), newEdge("check", "record", "是"), newEdge("check", "notice", "否"),
        newEdge("record", "finish"), newEdge("notice", "finish")],
    },
  };
  return { kind, level: "level1", ...examples[kind] };
}
