import React, { useState, useEffect, useRef } from 'react';
import { Send } from 'lucide-react';
import ReactMarkdown from 'react-markdown';
import { motion } from 'framer-motion';

export default function Chat() {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const messagesEndRef = useRef(null);
  const wsRef = useRef(null);

  useEffect(() => {
    const socket = new WebSocket('ws://' + window.location.host + '/ws/chat');
    wsRef.current = socket;

    socket.onmessage = (event) => {
      // Under React 18 StrictMode (and on any reconnect), this effect can run
      // more than once, potentially leaving a stale socket briefly alive
      // alongside the current one. Ignoring messages from anything but the
      // currently-tracked socket prevents a stale connection's echoed
      // response from being appended into the same message and producing
      // duplicated/interleaved text.
      if (wsRef.current !== socket) return;

      const msgData = JSON.parse(event.data);
      if (msgData.type === 'done') {
        setSending(false);
        // React 18 StrictMode (dev mode) deliberately invokes state updater
        // functions twice to catch impurity -- mutating `prev`'s nested
        // objects here (instead of returning new ones) would apply this
        // update twice, since both invocations share the same underlying
        // message object. Always build a new array and a new object, never
        // mutate prev[i] in place.
        setMessages((prev) => {
          const lastIndex = prev.length - 1;
          if (lastIndex < 0 || prev[lastIndex].role !== 'assistant') return prev;
          const updated = [...prev];
          updated[lastIndex] = {
            ...updated[lastIndex],
            streaming: false,
            ...(msgData.images && msgData.images.length > 0 ? { images: msgData.images } : {}),
          };
          return updated;
        });
      } else if (msgData.type === 'error') {
        setSending(false);
      } else if (msgData.type === 'chunk') {
        const textChunk = msgData.data || '';
        setMessages((prev) => {
          const lastIndex = prev.length - 1;
          if (lastIndex >= 0 && prev[lastIndex].role === 'assistant' && prev[lastIndex].streaming) {
            const updated = [...prev];
            updated[lastIndex] = { ...updated[lastIndex], content: updated[lastIndex].content + textChunk };
            return updated;
          }
          return [...prev, { role: 'assistant', content: textChunk, streaming: true }];
        });
      }
    };

    return () => {
      if (wsRef.current === socket) {
        wsRef.current = null;
      }
      socket.close();
    };
  }, []);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  const handleSend = () => {
    if (!input.trim() || !wsRef.current || sending) return;
    const userMsg = input.trim();
    setMessages(prev => [...prev, { role: 'user', content: userMsg }]);
    wsRef.current.send(JSON.stringify({ message: userMsg, doc_ids: [], conversation_id: 'default' }));
    setInput('');
    setSending(true);
  };

  return (
    <div className="chat-container glass-panel">
      <div className="messages-area">
        {messages.map((msg, i) => (
          <motion.div
            key={i}
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            className={`message ${msg.role}`}
          >
            <ReactMarkdown>{msg.content}</ReactMarkdown>
            {msg.images && msg.images.length > 0 && (
              <div className="message-images">
                {msg.images.map((img, imgIdx) => (
                  <figure key={imgIdx} className="message-image">
                    <img src={img.data_url} alt={img.caption || 'Reference screenshot'} />
                    {img.caption && <figcaption>{img.caption}</figcaption>}
                  </figure>
                ))}
              </div>
            )}
          </motion.div>
        ))}
        <div ref={messagesEndRef} />
      </div>
      <div className="chat-input-area">
        <input
          type="text"
          className="input-field"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyPress={(e) => e.key === 'Enter' && handleSend()}
          placeholder="Ask a question..."
          disabled={sending}
        />
        <button className="btn btn-primary" onClick={handleSend} disabled={sending}>
          <Send size={20} />
        </button>
      </div>
    </div>
  );
}
