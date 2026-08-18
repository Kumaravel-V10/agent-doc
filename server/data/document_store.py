"""
Document Store - JSON-based persistence for document metadata.
"""

import json
import os
from typing import List, Optional, Dict, Any
from datetime import datetime


class DocumentStore:
    """Manages document metadata with JSON file persistence."""
    
    def __init__(self, filepath: str):
        """
        Initialize document store.
        
        Args:
            filepath: Path to JSON file for persistence
        """
        self.filepath = filepath
        self.documents: Dict[str, Dict[str, Any]] = {}
        self._load()
    
    def _load(self):
        """Load documents from JSON file."""
        if os.path.exists(self.filepath):
            try:
                with open(self.filepath, 'r', encoding='utf-8') as f:
                    self.documents = json.load(f)
            except (json.JSONDecodeError, IOError) as e:
                print(f"[WARNING] Could not load documents from {self.filepath}: {e}")
                self.documents = {}
        else:
            self.documents = {}
    
    def _save(self):
        """Save documents to JSON file."""
        try:
            os.makedirs(os.path.dirname(self.filepath), exist_ok=True)
            with open(self.filepath, 'w', encoding='utf-8') as f:
                json.dump(self.documents, f, indent=2, ensure_ascii=False)
        except IOError as e:
            print(f"[ERROR] Could not save documents to {self.filepath}: {e}")
    
    def add(self, doc_meta: Dict[str, Any]) -> None:
        """
        Add a document to the store.
        
        Args:
            doc_meta: Document metadata dictionary with 'id' field
        """
        doc_id = doc_meta.get('id')
        if not doc_id:
            raise ValueError("Document metadata must include 'id' field")
        
        # Add timestamp if not present
        if 'created_at' not in doc_meta:
            doc_meta['created_at'] = datetime.utcnow().isoformat()
        
        self.documents[doc_id] = doc_meta
        self._save()
    
    def get(self, doc_id: str) -> Optional[Dict[str, Any]]:
        """
        Get a document by ID.
        
        Args:
            doc_id: Document ID
            
        Returns:
            Document metadata or None if not found
        """
        return self.documents.get(doc_id)
    
    def list_all(self) -> List[Dict[str, Any]]:
        """
        List all documents.
        
        Returns:
            List of all document metadata
        """
        return list(self.documents.values())
    
    def delete(self, doc_id: str) -> bool:
        """
        Delete a document by ID.
        
        Args:
            doc_id: Document ID
            
        Returns:
            True if deleted, False if not found
        """
        if doc_id in self.documents:
            del self.documents[doc_id]
            self._save()
            return True
        return False
    
    def update(self, doc_id: str, doc_meta: Dict[str, Any]) -> bool:
        """
        Update a document by ID.
        
        Args:
            doc_id: Document ID
            doc_meta: Updated document metadata
            
        Returns:
            True if updated, False if not found
        """
        if doc_id in self.documents:
            doc_meta['id'] = doc_id
            doc_meta['updated_at'] = datetime.utcnow().isoformat()
            self.documents[doc_id] = doc_meta
            self._save()
            return True
        return False
    
    def count(self) -> int:
        """
        Get the number of documents.
        
        Returns:
            Number of documents in the store
        """
        return len(self.documents)
