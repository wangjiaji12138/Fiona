CREATE TABLE IF NOT EXISTS papers (
 doc_id VARCHAR(300) PRIMARY KEY, filename TEXT NOT NULL, file_path TEXT NOT NULL,
 domain VARCHAR(255) NOT NULL, title TEXT, authors JSON, year SMALLINT NOT NULL,
 venue VARCHAR(255) NOT NULL, abstract MEDIUMTEXT,
 state ENUM('registered','parsed','chunked','indexed') NOT NULL,
 INDEX (state), INDEX (year,venue)
);
CREATE TABLE IF NOT EXISTS document_info (
 doc_id VARCHAR(300) PRIMARY KEY, coordinates JSON NOT NULL, index_source VARCHAR(64),
 FOREIGN KEY (doc_id) REFERENCES papers(doc_id)
);
CREATE TABLE IF NOT EXISTS sections (
 doc_id VARCHAR(300), section_id VARCHAR(32), position_idx INT NOT NULL,
 name TEXT, section_path JSON, parent_id VARCHAR(32),
 PRIMARY KEY(doc_id,section_id),
 FOREIGN KEY (doc_id) REFERENCES document_info(doc_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS blocks (
 doc_id VARCHAR(300), page_idx INT, block_idx INT, position_idx INT NOT NULL,
 section_id VARCHAR(32), block_type VARCHAR(64), role_name VARCHAR(64),
 content MEDIUMTEXT, bbox JSON, image_source TEXT, needs_review BOOLEAN,
 attributes JSON NOT NULL,
 PRIMARY KEY(doc_id,page_idx,block_idx),
 FOREIGN KEY (doc_id) REFERENCES document_info(doc_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS chunks (
 chunk_id VARCHAR(340) PRIMARY KEY, doc_id VARCHAR(300) NOT NULL,
 position_idx INT NOT NULL, section_id VARCHAR(32), chunk_type VARCHAR(64),
 content MEDIUMTEXT NOT NULL, shared_prefix JSON, table_fragment JSON,
 UNIQUE(doc_id,position_idx), UNIQUE(doc_id,chunk_id),
 FOREIGN KEY (doc_id,section_id) REFERENCES sections(doc_id,section_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS chunk_sources (
 doc_id VARCHAR(300), chunk_id VARCHAR(340), position_idx INT,
 page_idx INT NOT NULL, block_idx INT NOT NULL, source_field VARCHAR(128),
 source_start INT, source_end INT, chunk_start INT, chunk_end INT,
 PRIMARY KEY(chunk_id,position_idx),
 FOREIGN KEY(doc_id,chunk_id) REFERENCES chunks(doc_id,chunk_id) ON DELETE CASCADE,
 FOREIGN KEY(doc_id,page_idx,block_idx) REFERENCES blocks(doc_id,page_idx,block_idx) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS chunk_objects (
 chunk_id VARCHAR(340), position_idx INT, object_type VARCHAR(64), start_offset INT, end_offset INT,
 PRIMARY KEY(chunk_id,position_idx),
 FOREIGN KEY(chunk_id) REFERENCES chunks(chunk_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS paper_references (
 doc_id VARCHAR(300), position_idx INT, reference_idx INT, title TEXT,
 PRIMARY KEY(doc_id,position_idx),
 FOREIGN KEY(doc_id) REFERENCES document_info(doc_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS index_records (
 doc_id VARCHAR(300) PRIMARY KEY, fingerprint CHAR(64), model TEXT,
 chunk_count INT, indexed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
 FOREIGN KEY(doc_id) REFERENCES document_info(doc_id) ON DELETE CASCADE
);
