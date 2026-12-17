import mascot from "../assets/mascot.png";
import "../styles/mascot.css";

export default function Mascot({ text = "思考中..." }: { text?: string }) {
  return (
    <div className="mascot-thinking">
      <img
        className="mascot-thinking-img"
        src={mascot}
        alt="thinking"
        draggable={false}
      />
      <span className="mascot-thinking-text">{text}</span>
    </div>
  );
}
