// 运行中任务登记表：按项目 ID 记录，每个项目同一时间只允许一个长任务。
// 任务与 HTTP 连接解耦——刷新页面断开 SSE 不会中断任务，
// 重新进入项目时可以通过 GET /api/projects/:id/task 接上进度。

const running = new Map(); // projectId -> { kind, progress, startedAt, listeners }

export function isRunning(id) {
  return running.has(id);
}

export function getRunning(id) {
  const t = running.get(id);
  if (!t) return null;
  return { kind: t.kind, progress: t.progress, startedAt: t.startedAt };
}

/**
 * 启动一个长任务。已有任务在跑时返回 null（不启动新任务）。
 * work: async (emit) => result
 */
export function startTask(id, kind, work) {
  if (running.has(id)) return null;
  const task = { kind, progress: null, startedAt: Date.now(), listeners: new Set() };
  running.set(id, task);

  const emit = (p) => {
    task.progress = p;
    for (const fn of task.listeners) fn({ event: 'progress', data: p });
  };

  Promise.resolve()
    .then(() => work(emit))
    .then((result) => {
      for (const fn of task.listeners) fn({ event: 'done', data: result });
    })
    .catch((e) => {
      for (const fn of task.listeners) fn({ event: 'error', data: { error: e.message || String(e) } });
    })
    .finally(() => {
      running.delete(id);
    });

  return task;
}

/** 订阅任务事件，返回取消订阅函数。会先补发一次当前进度。 */
export function attachTask(task, listener) {
  task.listeners.add(listener);
  if (task.progress) listener({ event: 'progress', data: task.progress });
  return () => task.listeners.delete(listener);
}
