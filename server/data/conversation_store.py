"""
Conversation Store - JSON-based persistence for chat conversations.
"""

import json
import os
from typing import List, Optional, Dict, Any
from datetime import datetime


class ConversationStore:
    """Manages conversation history with JSON file persistence."""
    
    def __init__(self, filepath: str):
        """
        Initialize conversation store.
        
        Args:
            filepath: Path to JSON file for persistence
        """
        self.filepath = filepath
        self.conversations: Dict[str, Dict[str, Any]] = {}
        self._load()
    
    def _load(self):
        """Load conversations from JSON file."""
        if os.path.exists(self.filepath):
            try:
                with open(self.filepath, 'r', encoding='utf-8') as f:
                    self.conversations = json.load(f)
            except (json.JSONDecodeError, IOError) as e:
                print(f"[WARNING] Could not load conversations from {self.filepath}: {e}")
                self.conversations = {}
        else:
            self.conversations = {}
    
    def _save(self):
        """Save conversations to JSON file."""
        try:
            os.makedirs(os.path.dirname(self.filepath), exist_ok=True)
            with open(self.filepath, 'w', encoding='utf-8') as f:
                json.dump(self.conversations, f, indent=2, ensure_ascii=False)
        except IOError as e:
            print(f"[ERROR] Could not save conversations to {self.filepath}: {e}")
    
    def add(self, conversation: Dict[str, Any]) -> None:
        """
        Add a conversation to the store.
        
        Args:
            conversation: Conversation dictionary with 'id' field
        """
        conv_id = conversation.get('id')
        if not conv_id:
            raise ValueError("Conversation must include 'id' field")
        
        # Add timestamp if not present
        if 'created_at' not in conversation:
            conversation['created_at'] = datetime.utcnow().isoformat()
        
        # Initialize messages if not present
        if 'messages' not in conversation:
            conversation['messages'] = []
        
        self.conversations[conv_id] = conversation
        self._save()
    
    def get(self, conv_id: str) -> Optional[Dict[str, Any]]:
        """
        Get a conversation by ID.
        
        Args:
            conv_id: Conversation ID
            
        Returns:
            Conversation dictionary or None if not found
        """
        return self.conversations.get(conv_id)
    
    def list_all(self) -> List[Dict[str, Any]]:
        """
        List all conversations.
        
        Returns:
            List of all conversations
        """
        return list(self.conversations.values())
    
    def update(self, conv_id: str, conversation: Dict[str, Any]) -> bool:
        """
        Update a conversation by ID.
        
        Args:
            conv_id: Conversation ID
            conversation: Updated conversation dictionary
            
        Returns:
            True if updated, False if not found
        """
        if conv_id in self.conversations:
            conversation['id'] = conv_id
            conversation['updated_at'] = datetime.utcnow().isoformat()
            self.conversations[conv_id] = conversation
            self._save()
            return True
        return False
    
    def delete(self, conv_id: str) -> bool:
        """
        Delete a conversation by ID.
        
        Args:
            conv_id: Conversation ID
            
        Returns:
            True if deleted, False if not found
        """
        if conv_id in self.conversations:
            del self.conversations[conv_id]
            self._save()
            return True
        return False
    
    def count(self) -> int:
        """
        Get the number of conversations.
        
        Returns:
            Number of conversations in the store
        """
        return len(self.conversations)
    
    def add_message(self, conv_id: str, message: Dict[str, Any]) -> bool:
        """
        Add a message to an existing conversation.
        
        Args:
            conv_id: Conversation ID
            message: Message dictionary
            
        Returns:
            True if message added, False if conversation not found
        """
        conversation = self.get(conv_id)
        if conversation:
            if 'messages' not in conversation:
                conversation['messages'] = []
            
            # Add timestamp to message if not present
            if 'timestamp' not in message:
                message['timestamp'] = datetime.utcnow().isoformat()
            
            conversation['messages'].append(message)
            return self.update(conv_id, conversation)
        return False
