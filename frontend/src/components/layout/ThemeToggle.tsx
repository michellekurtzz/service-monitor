import { useTheme } from "../../hooks/ThemeProvider";
import Icon from "../icons/Icon";

export default function ThemeToggle() {
  const { theme, toggleTheme } = useTheme();
  const nextTheme = theme === "light" ? "dark" : "light";

  return (
    <button
      className="theme-toggle"
      type="button"
      onClick={toggleTheme}
      aria-label={`Switch to ${nextTheme} theme`}
      title={`Switch to ${nextTheme} theme`}
    >
      <Icon name={theme === "light" ? "moon" : "sun"} size={16} />
      <span>{theme === "light" ? "Dark appearance" : "Light appearance"}</span>
    </button>
  );
}
