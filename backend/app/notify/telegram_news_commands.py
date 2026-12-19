from __future__ import annotations


class TelegramNewsCommands:
    @staticmethod
    def _news_text(category: str) -> str:
        from app.api.news import list_news

        result = list_news(category=category, q=None, limit=5, offset=0)
        items = result["items"]
        if not items:
            return f"No recent articles in {category.replace('_', ' ')}."
        lines = [f"Latest {category.replace('_', ' ')} articles"]
        for item in items:
            title = str(item.get("title") or "Untitled")
            url = str(item.get("url") or "")
            summary = str(item.get("summary") or "")
            importance = item.get("importance")
            rank = f"Importance {importance}/5 - " if importance else ""
            lines.append(f"- {title} ({url})\n  {rank}{summary}")
        return "\n".join(lines)
