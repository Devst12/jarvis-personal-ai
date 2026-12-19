import type { Article, PageResult } from "@/lib/api";
import { serverApi } from "@/lib/server-api";
import NewsClient from "./client";

export default async function NewsPage() {
  const initial = await serverApi<PageResult<Article>>("news?limit=24&offset=0");
  return <NewsClient initial={initial} />;
}
